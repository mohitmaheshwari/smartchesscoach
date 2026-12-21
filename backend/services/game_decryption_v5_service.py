"""
Game Decryption V5 Service - "Thinking Simulator"
==================================================

Vision: Teach HOW to think, not just WHAT to play.

Key Principles:
1. EVERY move gets coaching (user + opponent)
2. Plans > Moves (transferable knowledge)
3. LLM = Language translator ONLY (all logic from existing layers)
4. Smart theory (track what user has understood)
5. Simple language (1200-friendly)

Architecture:
┌─────────────────────────────────────────────────────────────────┐
│  1. STOCKFISH LAYER - Get eval, best move, PV (the future)     │
├─────────────────────────────────────────────────────────────────┤
│  2. LOGIC LAYER - Existing services                            │
│     - chess_theory_service → opening/endgame/tactical match    │
│     - line_parser → PV analysis, pattern detection             │
│     - thinking_coach → principle-based feedback                │
│     - coaching_answer → thinking pattern detection             │
├─────────────────────────────────────────────────────────────────┤
│  3. PLAN EXTRACTION - Turn PV into a PLAN (not just moves)     │
├─────────────────────────────────────────────────────────────────┤
│  4. MEMORY CHECK - Has user seen this concept? Acknowledged?   │
├─────────────────────────────────────────────────────────────────┤
│  5. LANGUAGE LAYER - LLM for key moments, templates for rest   │
└─────────────────────────────────────────────────────────────────┘
"""

import chess
import chess.pgn
import json
import os
import io
import re
import logging
import asyncio
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple
from dataclasses import dataclass, asdict, field, replace
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

# V5 coaching version — increment when coaching logic changes to trigger re-generation
# v110 (2026-06-06): OPP-SIDE FAILURE-MODE PREDICATE FRAMEWORK (Phase 0 + 1).
# Permanent fix for "opponent's move is a mistake but doesn't say WHY" (fb_4899b11157fa
# Nbd7, fb_9f984e9753fc Nxf7 class). Phase 0: stockfish_service now STORES opponent
# best_move + PV for opp mistakes/blunders (previously computed then discarded), in a
# separate opponent_move_evaluations list; V5 merges it into eval_lookup so opp moves
# carry best_move + PV. Phase 1: caption_facts computes opp_failure_missed_capture +
# opp_failure_missed_mate; R12_blunder.json gains failure_mode_clauses_opp +
# opp_with_failure variants. Result: "Opponent's Nbd7 is a mistake — they had Qxd4,
# grabbing your pawn on d4 for free. Play O-O." auto-generates for ALL opp-missed-capture
# positions. Requires FULL RE-ANALYSIS (not just regen) for existing games to get opp
# data — new games get it automatically. traded_active_for_inactive + quiet_when_threatened
# variants filed for next session (CAPTION_BACKLOG).
# v109 (2026-06-06): PERMANENT FIX — authored_caption_overrides lookup was silently
# skipped on every regen because callers omitted the optional game_id parameter to
# generate_game_decryption_v5. coach.py and analysis_worker.py now pass game_id
# explicitly. Added a loud warning log when game_id is None so future regressions
# are caught immediately. Bumping forces regen so existing stored captions pick up
# all the overrides that have been written but never applied (including
# fb_4899b11157fa Nbd7 and any others sitting in authored_caption_overrides
# unconsumed).
# v108 (2026-06-06): force regen for the fb_4899b11157fa Nbd7 override. v107 bump
# happened BEFORE the override row was written, so regen produced the bare template
# and cached it. The override row was written AFTER the regen consumed v107. Need
# another bump to invalidate the cached render so the new override row gets picked
# up on next read. Architecture follow-up: the override layer should be checked on
# every read, not just during regen, so future override writes don't require a
# version bump. Filed for next session.
# v107 (2026-06-06): single manual override added for fb_4899b11157fa (Nbd7 m9 of game
# 1780f8bc) after engine verification (Stockfish depth 20 best_move=Qxd4). Engine-truth
# caption: 'Opponent's Nbd7 missed the free pawn on d4 — Qxd4 would have grabbed it cleanly.
# Play O-O — secure your king; the structure dodged a hit.' This is the same position
# where the existing fb_ec0098264c8e override flags 9.Qe2 as abandoning d4. Triggered the
# [[feedback_query_engine_before_authoring]] memory rule + the opp-side failure-mode
# predicate scope docs/opp_failure_mode_predicate_scope.md.
# v106 (2026-06-06): authoring-override batch applied — 22 new authored caption overrides
# went live (11 from tonight's Parth submissions: c6/f5/Rh4/c3/d6/Bf4/e5/Nxd5/cxd5/g5/Nxg3
# + 11 pre-existing pending submissions). 77 existing overrides refreshed. Bumping forces
# regen so stored decryption_v5_data picks up the new override layer on next read. Skipped
# fb_4d2363f0539b (Qe2) by manual decision — existing fb_ec0098264c8e override is more
# concrete (names Qxd4 + O-O explicitly).
# v105 (2026-06-06): two Parth fixes — (1) R12 recapture collision: when played + opp_reply
# both land on same square, switch to 'hangs your {piece} — opponent recaptures on {square}'
# instead of tautology 'Bxe5 hangs to Bxe5' (fb_22528b6266b1); (2) worst-placed-piece voice
# rewrite: 'Your knight on h3 has only 2 legal moves' → 'Your knight on h3 is passive —
# squeezed for space' (fb_68adf27b28c1, fb_2ad6a3fb208e). Bumping forces regen so existing
# stored decryption_v5_data picks up both fixes on next read.

def _v5_tactic_trigger(fen_before, best_san):
    """Is the engine's move a bigger piece taking a SMALLER DEFENDED one?

    Mohit's rule, in his words: "a bigger piece is taking up a smaller
    defended piece and stockfish suggests it really as a top move". The
    contradiction is the whole signal. A capture like that loses material on
    the square -- that is what "defended by something cheaper" means -- so
    when the engine still calls it best, something is coming that the player
    cannot see. Nxe4 is the shape: a knight takes a pawn the c3 knight
    guards, and the point is the fork two plies later.

    An UNDEFENDED capture is not this. "Qxa1 -- a1 has no defender, so you
    win a free rook" went into a review list under a looser version of this
    rule and he threw it straight back: "this is exchanging queen, no
    tactic". Winning loose material teaches nothing about tactics; it is
    just counting.

    Returns {attacker, victim, square, defenders} or None. En passant
    resolves to the square the captured pawn stands on, not the one the
    capturing pawn lands on.
    """
    if not fen_before or not best_san:
        return None
    try:
        import chess as _chess
        board = _chess.Board(str(fen_before))
        move = board.parse_san(str(best_san))
    except Exception:
        return None
    if not board.is_capture(move):
        return None
    attacker = board.piece_at(move.from_square)
    square = move.to_square
    if board.is_en_passant(move):
        square += -8 if board.turn == _chess.WHITE else 8
    victim = board.piece_at(square)
    if attacker is None or victim is None:
        return None
    try:
        from services.caption_facts import PIECE_VALUE_CP as _V
    except Exception:
        return None
    # Strictly smaller. A knight taking a bishop is an even trade, not a
    # paradox -- an earlier draft used "no greater than" and swept in 181
    # pawn-takes-pawn and 108 bishop-takes-knight.
    if _V.get(victim.piece_type, 0) >= _V.get(attacker.piece_type, 0):
        return None
    # Guards of the LANDING square, minus the victim itself, which cannot
    # defend the square it is standing on.
    defenders = [d for d in board.attackers(not board.turn, move.to_square)
                 if d != square]
    if not defenders:
        return None
    return {
        "attacker": _chess.piece_name(attacker.piece_type),
        "victim": _chess.piece_name(victim.piece_type),
        "square": _chess.square_name(square),
        "defenders": [_chess.square_name(d) for d in defenders],
    }


def _v5_line_steps(fen_before, played_san, best_san, pv_played, pv_best,
                   mover_is_user=None):
    """Both engine lines, narrated. Never raises: a card without steps is a
    card that renders the way it did yesterday."""
    try:
        from services.caption_pipeline import describe_line_steps
    except Exception:
        return None
    out = {}
    try:
        if played_san:
            out["played"] = describe_line_steps(fen_before, played_san,
                                                list(pv_played or ()),
                                                mover_is_user=mover_is_user)
    except Exception:
        out["played"] = []
    try:
        if best_san:
            out["best"] = describe_line_steps(fen_before, best_san,
                                              list(pv_best or ()),
                                              mover_is_user=mover_is_user)
    except Exception:
        out["best"] = []

    # The ARROWS answer to the same proof the sentence does.
    #
    # describe_line_steps marks a fork wherever a piece hits two men worth a
    # knight, which is the right bar for describing a line and the wrong one
    # for drawing a red arrow at a player. Measured over 61 games: 58 cards
    # would have drawn fork arrows and 38 of them -- 66% -- are forks the
    # caption refuses to claim, because the line never pays, the forking
    # piece can just be taken, or it lands too deep to teach. One of them is
    # "Rf7: It forks the knight and the knight" on a line that wins nothing.
    #
    # So the squares survive only on the ply _line_fork_payoff backs. The
    # sentence in the step keeps its wording, because that text is the
    # engine-paths panel's and is diagnostic; what a player sees drawn on a
    # board now needs the same evidence as what a caption says.
    try:
        from services.caption_facts import _line_fork_payoff
        import chess as _chess

        backed_ply = None
        if best_san and pv_best and fen_before:
            _b = _chess.Board(str(fen_before))
            _proof = _line_fork_payoff(_b, _b.parse_san(str(best_san)),
                                       [str(x) for x in pv_best])
            if _proof is not None:
                backed_ply = _proof[3]
        for _key, _steps in out.items():
            for _i, _step in enumerate(_steps or []):
                if _key == "best" and _i == backed_ply:
                    continue
                if _step.get("fork_targets"):
                    _step["fork_targets"] = []
    except Exception:
        # Right-or-silent: if the proof cannot be run, no fork is drawn.
        for _steps in out.values():
            for _step in _steps or []:
                if isinstance(_step, dict) and _step.get("fork_targets"):
                    _step["fork_targets"] = []
    return out or None


V5_COACHING_VERSION = 299  # v299 (2026-12-21): a quiet move the other side can answer with an even trade says so ("Bh6 offers a bishop trade: if Bxh6, Qxh6 takes back."), not "a calm move that keeps your position solid" (services/caption_rules.py trade_offer); that sentence unlocks no tactic tag (card_reason.subjects), and the decided-position gate keeps it when the move played was the best move. v298 (2026-12-21): a pin, skewer or "lines up" line is said only when taking the piece that makes it costs the taker material (any piece that can take it, counted with legal moves); a capture whose piece is taken back evenly or better is said as the trade ("Qxd8 trades queens: Rxd8 takes back."), and otherwise the line gives way to the next rule (services/caption_rules.py _r03_holds). v297 (2026-12-21): "this is where the game changed" is said of one move only, the one the story and the page header name (student_evidence.turning_move); the size of a mistake in words is the card's grade; a check "only loses time" when no piece is given up for it; "X was a bit stronger" is a whole sentence. v296 (2026-12-20): one better move on a card, and nothing about a move nobody played (services/opening_note.py); a piece is free only when nothing was paid for it, and never "missed" when it was taken with another piece; "X covers d4" only when X is the guard; a move that still mates names the checkmate it passed; the best move is never called a mistake; a piece is a "sacrifice" only when the line takes it and it does not come back; the reason step no longer stops when the better move moved what their reply takes. v295 (2026-12-15): a real mistake while losing is called a mistake; an even trade is named as a trade; a line step says when nothing can take back. v294 (2026-12-15): a piece that is not free says what the capture costs; a capture that left another piece loose says so. v293 (2026-12-14): a move that lets in a forced mate is graded as one at any length when the search that scores it beside the best move sees the mate, even if the search of the position after it missed it (5a26ab68 17.Be3, mate in 8, read "inaccuracy"); such a move never gets "doesn't change much here" (88fa1cf8 44.Ra4, mate in 13). The mate is named in words only within seven plies, as before. v292 (2026-12-14): a move's grade reads the loss the analysis measured by scoring the played and the best move in one search, confirmed at depth 22 when it is over the inaccuracy bar (stockfish_service.measured_loss, stored as cp_loss_basis="same_root"); the swing between two separate searches no longer grades an opponent move, so galsanje 23...Nxf1, Stockfish's own move, is not "a small mistake" once the game is analysed again. v289 (2026-12-13): "your bishop can take it" is about the pawn before it, not the bishop; an exchange that gives more than one piece names all of it ("a bishop for a knight and two pawns"). v288 (2026-12-13): "leaves the queen hanging" and "nothing is guarding their rook" are held over the whole line too, and a lesson about free pieces goes when the free piece does. v287 (2026-12-13): "the exchange on c5 costs you a rook for a pawn" is held over the whole line like a free piece. v286 (2026-12-13): a card that calls a piece free, unguarded or taken for nothing says so only when the whole stored line leaves it lost (services/piece_claims.py over line_balance.lost_or_not); a piece the line wins back is said as what really comes back ("you get only a bishop back") or gives way to the better move's proved reason or a question; the line steps name each piece with its square and say "fork" only when the fork prover proves it. v285 (2026-12-13): a card names a fork only when the fork prover shows it wins material (position_reasons.is_proved_fork). v284 (2026-12-13): a trap's bait moment is called "A trap you walked into" / "A trap that worked", asks why with trap answers and a short reply to each, and keeps the safe move for next time. v283 (2026-12-13): a coach-plan moment that took a trap's bait is taught as the trap; line steps say "You castle" / "They castle". v282 (2026-12-13): the move that takes a trap's bait names the trap, what follows, what the game did, and the safe reply for next time. v281 (2026-12-13): a trap card teaches the trap: the bait, what taking it runs into, the safe reply, the cost. v279 (2026-12-11): a check, an only move, a trap warning and a missed mate say what is there. v269 (2026-12-10): a capture card reads who can really take back; opening advice stays in the opening; "already losing" reads the stored scores in their own unit. v268 (2026-12-10): a missed checkmate is never a bare card, and a game both moves leave won (or lost) says so. v267 (2026-12-10): no stray capital in "moves the pawn that was guarding". v266 (2026-12-10): a won game drawn by stalemate or repetition says so; the piece that pins is the one named; a piece traded off is not a piece won. v265 (2026-12-10): when both moves take the same piece the card says which piece should take; a piece won straight back is not a sacrifice. v264 (2026-12-10): the card checks read the first four moves of a saved line, as tested. v263 (2026-12-10): vague praise of the better move gives way to what it does; a trade is only a reason with why it helps. v261 (2026-12-10): a mistake card drops facts that are not why the move was a mistake ("your rook has very little room"). v260 (2026-12-10): a card that only named the better move gives the reason the board proves; an opponent's losing king move is not called safe. v259 (2026-12-10): "open line" captions say what the rook really does there. v258 (2026-12-10): "loses to", "fork" and "skewer" captions say what their reply really does. v257 (2026-12-10): every mistake card names the better move. v256 (2026-12-10): "comes straight back, loses time" only when that is what went wrong. v255 (2026-12-10): "it takes X" captions say what the trade really gains. v254 (2026-12-10): "it attacks X" captions name what is really under threat. v253 (2026-12-10): "also hits X" captions give the reason that holds up (card_reason.reword). v252 (2026-12-10): one reason per card (services/card_reason.py): the tag, the question, the Why and the arrows follow the caption. v251 (2026-12-10): an opening card is read off the position (services/opening_intro.py), not picked by the move's name. Mohit on a Pirc: 1.e4 d6 2.d4 said "Philidor-style ... blocked behind the d6 and e5 pawns" with no pawn on e5. v291 (2026-12-14): a line step says a piece "gives itself up" only when that piece is really lost, not when it is swapped for an equal piece (24.Qxe5 Qxe5 is a queen trade). v290 (2026-12-14): a fork names every piece it hits once, on the card, the line step and the arrows ("checks your king on g1 and attacks your queen on d4 and your rook on e1"); the opening words call a game level only within half a pawn. v289 (2026-12-13): "your bishop can take it" is about the pawn before it, not the bishop; an exchange that gives more than one piece names all of it ("a bishop for a knight and two pawns"). v288 (2026-12-13): "leaves the queen hanging" and "nothing is guarding their rook" are held over the whole line too, and a lesson about free pieces goes when the free piece does. v287 (2026-12-13): "the exchange on c5 costs you a rook for a pawn" is held over the whole line like a free piece. v286 (2026-12-13): a card that calls a piece free, unguarded or taken for nothing says so only when the whole stored line leaves it lost (services/piece_claims.py over line_balance.lost_or_not); a piece the line wins back is said as what really comes back ("you get only a bishop back") or gives way to the better move's proved reason or a question; the line steps name each piece with its square and say "fork" only when the fork prover proves it. v285 (2026-12-13): a card names a fork only when the fork prover shows it wins material (position_reasons.is_proved_fork). v284 (2026-12-13): a trap's bait moment is called "A trap you walked into" / "A trap that worked", asks why with trap answers and a short reply to each, and keeps the safe move for next time. v283 (2026-12-13): a coach-plan moment that took a trap's bait is taught as the trap; line steps say "You castle" / "They castle". v282 (2026-12-13): the move that takes a trap's bait names the trap, what follows, what the game did, and the safe reply for next time. v281 (2026-12-13): a trap card teaches the trap: the bait, what taking it runs into, the safe reply, the cost. v279 (2026-12-11): a check, an only move, a trap warning and a missed mate say what is there. v269 (2026-12-10): a capture card reads who can really take back; opening advice stays in the opening; "already losing" reads the stored scores in their own unit. v268 (2026-12-10): a missed checkmate is never a bare card, and a game both moves leave won (or lost) says so. v267 (2026-12-10): no stray capital in "moves the pawn that was guarding". v266 (2026-12-10): a won game drawn by stalemate or repetition says so; the piece that pins is the one named; a piece traded off is not a piece won. v265 (2026-12-10): when both moves take the same piece the card says which piece should take; a piece won straight back is not a sacrifice. v264 (2026-12-10): the card checks read the first four moves of a saved line, as tested. v263 (2026-12-10): vague praise of the better move gives way to what it does; a trade is only a reason with why it helps. v261 (2026-12-10): a mistake card drops facts that are not why the move was a mistake ("your rook has very little room"). v260 (2026-12-10): a card that only named the better move gives the reason the board proves; an opponent's losing king move is not called safe. v259 (2026-12-10): "open line" captions say what the rook really does there. v258 (2026-12-10): "loses to", "fork" and "skewer" captions say what their reply really does. v257 (2026-12-10): every mistake card names the better move. v256 (2026-12-10): "comes straight back, loses time" only when that is what went wrong. v255 (2026-12-10): "it takes X" captions say what the trade really gains. v254 (2026-12-10): "it attacks X" captions name what is really under threat. v253 (2026-12-10): "also hits X" captions give the reason that holds up (card_reason.reword). v252 (2026-12-10): one reason per card (services/card_reason.py): the tag, the question, the Why and the arrows follow the caption. v251 (2026-12-10): an opening card is read off the position (services/opening_intro.py), not picked by the move's name. Mohit on a Pirc: 1.e4 d6 2.d4 said "Philidor-style ... blocked behind the d6 and e5 pawns" with no pawn on e5.
# v250 (2026-11-27): a personalized-review card that read a stored engine line aloud ("After Qd2, the line is Qd2, Nc4, Qc1, Ba3, Rd2. When every recapture is counted, you give up a rook, a bishop, and a knight..." -- five moves with no capture in them, then a count of pieces taken further down) now carries teaching.explain_from_engine, and the card asks the why engine for the reason instead and shows its words (PersonalizedReviewCoach EngineReason, /coach/why). Mohit on that card: "this just tells the line straight up, we have an engine that should be called and should call LLM for translating to english". The three line-reading kinds are exchange_sequence, missed_material_opportunity and missed_forced_mate (game_review_event_adapter _LINE_READING_KINDS). When the engine finds no reason the card names the better move and says it cannot put the reason into words yet; the stored line, its principle and its arrows are not shown. The bump is what puts the flag on stored reviews. Scope: docs/why_shared_answer_scope.md. v249 (2026-11-13): a proved tactic leads a fault card. When a board prover (services/tactic_tags.py: Lichess precision 96-100%, 49 of 49 hand-checked tags true) confirms the move missed or allowed a fork, mate, back-rank mate, free piece, discovered attack, pin or skewer that happens on the move itself, the caption says exactly that from the prover's pieces and squares (services/tactic_caption.py) and keeps the card's lesson ending, with arrows from the same squares. See tests/test_tactic_caption.py. v248 (2026-11-13): stored model captions (gpt-6-luna, written at analysis time) no longer reach the card. Every one of the 87 shown on Mohit's 8 newest reviews was read against its board: 32 true, 22 weak, 33 wrong (38%) -- whose piece it is, moves narrated backwards, wins that are not there, "a fine move" on a blunder, leaked prompt text. framework.decide drops them unless REVIEW_STORED_MODEL_CAPTIONS=1. Dry run on those 8 reviews: 78 of 93 such cards keep the pipeline's rule text, 15 go bare or empty (to be filled by board-proved captions). See tests/test_caption_follows_card_grade.py. v247 (2026-11-13): an opponent mistake card whose words name no move of ours and that draws nothing gets one sentence naming our best answer and what it does ("Your best answer is Qb8+: it checks the king."), drawn from the same board check (caption_pipeline.opponent_answer_named over _reply_attack_arrows). Mohit, asked whether to rewrite the caption or always draw the reply: "best of both". Quiet answers get nothing; a card already naming our move keeps its one recommendation. Dry run on 8 reviews: 3 captions gain the sentence; opponent mistake cards with an arrow 40 -> 44 of 52 across v246+v247. Scope: docs/opponent_answer_named_scope.md. v246 (2026-11-13): an opponent card's arrows follow the words it ships with. Mohit: "game review doesn't build arrows when opponent makes mistake". The pipeline chose an opponent card's picture from its own caption, and the review service then replaced the caption (stored model sentence, verify-softened sentence) without choosing again, so 3c8d0751 29.Bxb7 read "it lets Qg5+ come in with check" over an empty board. caption_pipeline.repick_opponent_arrows runs where the card is written: a card with no arrows gets the reply the shipped words name (the next position's best move or the first move of the line, legal on the board shown); a card with arrows keeps them unless the words name THEIR better move with the same letters as our reply (7.Nf3: "instead of e6" was White's e5-e6, the arrow drew Black's e7-e6). Dry run on 8 reviews: 4 opponent cards gain a picture, 1 loses a contradicting one, nothing else changes. See tests/test_opponent_arrows_follow_the_shipped_words.py. v245 (2026-11-12): the 2026-11-06 "captions read the whole line" work, rebased onto v244 after Mohit chose to bring it up to date before the board-meaning caption build; its own record is the v241 entry below (241 was never deployed). v244 (2026-11-12): three caption bugs found by reading all 56 mistake and blunder cards of six reviews. (1) The reply-gap sentence "That lets them play X" was appended after "Y was better here" and read as the better move's consequence ("Rxe7 was better here. That lets them play Qxe1 with check", 7286e2f5 m26, where Rxe7 removes the queen); it now names the played move when the card already named the better one. (2) "X is fine -- you're still winning" under a Mistake badge now reads "X keeps you winning, but it was not the best move". (3) A stored model caption is checked on the card's board before it replaces the card's text (services/caption_side_check.py): whose piece is on the square, whether the move really left it unguarded, and no "is fine" under a mistake or worse. Dry run on the six reviews: 11 of 132 cards change, all intended. See tests/test_caption_side_check.py. v243 (2026-11-11): a card graded good no longer shows a mistake sentence written at analysis time. Mohit on 4...Bc5 (badge Good, caption "Bc5 misses that chance"): "it's not a bad move, but captions suggest it as a bad move". The worker wrote a fault caption for every 40cp+ move; the card grades with the player's level filter. Measured: 574 of 10,557 user cards in 300 recent reviews. Now one grade decides both: the worker grades with services.severity (classify_severity + level_softened + min_cp_explain_for_rating, the card's own rules) and writes a "fine move, X was a little better" line for a good move; framework.decide drops a stored sentence whose kind disagrees with the card's grade; the narrator/floor block keys off the grade, not raw cp. v242 (2026-11-10): a loose-piece card names the move that really keeps the piece, and the square it is really kept on. Mohit's game 8bf001ce move 8 read "Qf3 left your queen on f3 available. Their knight on e5 could win it with Nxf3+. Bxe6 would have kept the queen on f3." The queen stood on d1 until Qf3 moved it, so every other move kept it there, and Bxe6 was only the first legal move tried -- a bishop given for a pawn -- while the engine's Bd2 keeps it too. caption_facts._material_loss_avoidable_with now tries the engine's move first, then a move that leaves nothing hanging; the cause carries avoidable_keeps_on and affected_from, and the adapter says "Before Qf3, your queen was safe on d1. Bd2 would have kept it there." (241 is taken by the unmerged claude/why-queue and claude/caption-line-claims branches.) See tests/test_legal_material_loss_attribution.py. v240 (2026-11-05): the cards are built from the position the PGN says the game began in. The replay loop started from chess.Board(), the standard start, so a lichess "From Position" game (thematic arenas carry [Variant "From Position"], [FEN "..."], [SetUp "1"]) or a Chess960 game diverged at ply 0: no card's fen_before matched an engine row, so every card came out good / 0 cp / silent, with no caption and no why button, and the SANs were taken on the wrong board ("hxh4", "Qxc2", "Bxe3" on 10c92688, moves Mohit never played). Mohit on that game, a Benoni arena the engine faulted on 7 of his 12 moves (Bd2 and O-O-O at 405 and 433 cp): "why no caption and analysis here?". Found 2026-11-02 on 679afe44 (46 games, 11 users then; 53 analysed games across 13 users today), applied now that he said go. game.board() at the replay; the three SAN-history replays of board.move_stack (book gate, opponent-move history, caption history) go through _san_history, which starts from board.root(); whose move it is comes from board.turn, as on the engine side. The affected games are regenerated by scripts/regen_specific_games.py right after the deploy; the bump catches anything that list missed. v239 (2026-11-05): the book-move gate checks the move, not the opening. Mohit on 5e68fc88 move 6, a card reading "Be2 was a mistake. Be3 was better. That lets them take the knight on f3 with Bxf3." under a Mistake badge and with no why button: "it doesn't show why bad button?". The stored card carried severity=good and severity_canonical=good at 113 cp: is_book_opening_move had withdrawn both, because its first check asked detect_opening_from_moves about the sequence and that detector names an opening from a fixed PREFIX (e4 d5 is already "Scandinavian"), so every move after the prefix at up to 120 cp was "book" -- Nb5 passed in the same position. The caption pipeline never sees that override for its words (severity_override reaches the Socratic and shape gates only), so the sentence and the badge, which leads with the caption's word, kept saying mistake while the why button, which reads the two grades, stayed away. Measured on the stored cards: 20,139 games, 129,506 of our cards in the first 13 plies, 653 graded good at 30+ cp; the old check had called 550 of them book, the repaired check (opening_mastery.known_line_covers: the whole sequence, candidate included, must sit inside a line the theory file holds) keeps 25, Check 2 (named opening, first 8 plies) keeps 346, Check 3 keeps 11, and 267 are released -- all at plies 8-12, 153 of them 30-59 cp, 32 of them 100-120 cp, 40 with a caption that already called them a fault. The released cards join the population the 2026-10-28 why button was built for: the grade stands, the practical tier still softens the badge, and the player can ask. The frontend half of the same fix (moveSeverity.js gradeOf also reads caption_severity_word, so a card that SAYS mistake always offers the button) ships with it. See tests/test_book_move_gate.py. v238 (2026-10-29): the card's severity_canonical is the GATED tier, so the UI stops resurrecting grades the pipeline withdrew. The card ships two grades: `severity`, which passes five sanity gates, and `severity_canonical`, which was re-derived from raw cp_loss at the card dict and passed none. The UI prefers canonical whenever severity reads good (frontend/src/lib/moveSeverity.js gradeOf, added 2026-10-28 for the real case where practical softening files an inaccuracy under good), so best-move-equals-played, mate delivered, mate still forced, forced recapture and book move were each undone on the way to the screen. Traced live on game_74fdbd74c468 by intercepting compute_severity_for_move: m44 Qh1# is checkmate, the helper returns good/good with played_is_mate=True, and the card carried severity_canonical="blunder" -- the player is told they blundered on the move that won the game. m28 Nc4 is the engine's own top move, helper returns context/good with best==played, card carried "inaccuracy". The fix keeps the two kinds of gate apart: a sanity gate (the engine did not fault this move) moves canonical too, a presentation gate (practical softening, the rating-band adaptive suppression) deliberately does not, because reaching past it is that field's purpose. See tests/test_canonical_severity_respects_gates.py. v237 (2026-10-28): the board animates on a contradiction, not on every card. Mohit on the v236 rule, which fired wherever the caption named a better move: "if you show it on all moves, it might just irritate user". Measured, he is right -- 481 cards over 62 games, 7.8 a game, 18 of 61 cards in his own game, and 72.6% of them one ply long, which is a board that lurches for no reason. His rule is narrower and better: "a bigger piece is taking up a smaller defended piece and stockfish suggests it really as a top move". That capture loses material on the square, so the engine calling it best IS the signal; Nxe4 is the shape, a knight taking a pawn the c3 knight guards. _v5_tactic_trigger computes it on the board and ships as tactic_trigger on the card, and the review page gates on nothing else. 87 cards over 201 games, 0.43 a game, in 55 of 201 games. The negative control is his too: a first pass used "smaller piece" without the defended test and put "Qxa1 -- a1 has no defender, so you win a free rook" in front of him, which he rejected -- "this is exchanging queen, no tactic". Winning loose material is counting, not tactics. Known from the same measurement and NOT addressed here: only 14 of the 87 have a fork to draw, 44 of 87 are lines that never bring the material back, and the same recommendation repeats on consecutive cards when the player keeps missing it -- Nxh3+ fires at moves 19, 20 and 21 of one game, so the same line animates three times. All three are his call after he reviews on real games. See tests/test_tactic_trigger.py.
# v241 (2026-11-06): captions read the whole line (docs/caption_line_reasoning_scope.md). Mohit on 3628ebef move 32, Rxe7 against Re6+: "why is this a mistake?", then "why did the UI caption didn't show the right when we saw it??". The card read "Rxe7 is a serious mistake. Re6+ was better -- it gives check, forcing your opponent to respond. When you spot a forcing move, check your opponent's response three moves deep before playing. That lets them take the rook on e7 with Qxe7." Three causes, three fixes. (1) The verifier judged "Re6+ was better -- it also hits the knight on e7" on the board after Rxe7, where the player's own rook stands on e7, and threw the sentence away; a relation claim in the clause about the better move is now proved on the board that move is played on, and must survive the opponent's first reply in the stored line (narrator_claim_verifier.best_move_relation_proves; tests/test_best_move_relation_claim_board.py). The floor sentence "Your opponent takes the X" names the piece the move itself took, not the piece the reply takes (9a1bc553 m21 said knight for a bishop). (2) The one-ply "That lets them take the X on Y with Z" named the first capture of an exchange and nothing after it; on ten of 38 current mistake cards probed it framed an even trade as a loss. The material half of the reply gap is now the exchange ledger read along both stored lines with the Why button's claim rules, on a mistake or worse; the check half stays one ply deep (caption_facts._reply_gap; tests/test_reply_gap.py). The ledger's two wording defects are fixed with it (the series sentence words the line's own net; a group names every piece that fell on its square). (3) Check first, take second: when both moves take the same piece on the same square, the king takes back after the played move and has stepped away after the better move's check, the card says so ("Rxe7 ends with their king taking back on e7. Re6+ was better -- it makes their king step away first, and then Rxe7 wins the knight with nothing to take back. Check first, take second.") and the Why button names the king instead of "picking up their knight on e7 for free" (services/reasoning/check_first.py; tests/test_reasoning_check_first.py, tests/test_check_first_caption.py). Measured on 20,259 games: 524 user cards have the shape, the family fires on 32, every one read against its line; 466 are silent because the recapture is not the king's. v240 (2026-11-05): the cards are built from the position the PGN says the game began in. The replay loop started from chess.Board(), the standard start, so a lichess "From Position" game (thematic arenas carry [Variant "From Position"], [FEN "..."], [SetUp "1"]) or a Chess960 game diverged at ply 0: no card's fen_before matched an engine row, so every card came out good / 0 cp / silent, with no caption and no why button, and the SANs were taken on the wrong board ("hxh4", "Qxc2", "Bxe3" on 10c92688, moves Mohit never played). Mohit on that game, a Benoni arena the engine faulted on 7 of his 12 moves (Bd2 and O-O-O at 405 and 433 cp): "why no caption and analysis here?". Found 2026-11-02 on 679afe44 (46 games, 11 users then; 53 analysed games across 13 users today), applied now that he said go. game.board() at the replay; the three SAN-history replays of board.move_stack (book gate, opponent-move history, caption history) go through _san_history, which starts from board.root(); whose move it is comes from board.turn, as on the engine side. The affected games are regenerated by scripts/regen_specific_games.py right after the deploy; the bump catches anything that list missed. v239 (2026-11-05): the book-move gate checks the move, not the opening. Mohit on 5e68fc88 move 6, a card reading "Be2 was a mistake. Be3 was better. That lets them take the knight on f3 with Bxf3." under a Mistake badge and with no why button: "it doesn't show why bad button?". The stored card carried severity=good and severity_canonical=good at 113 cp: is_book_opening_move had withdrawn both, because its first check asked detect_opening_from_moves about the sequence and that detector names an opening from a fixed PREFIX (e4 d5 is already "Scandinavian"), so every move after the prefix at up to 120 cp was "book" -- Nb5 passed in the same position. The caption pipeline never sees that override for its words (severity_override reaches the Socratic and shape gates only), so the sentence and the badge, which leads with the caption's word, kept saying mistake while the why button, which reads the two grades, stayed away. Measured on the stored cards: 20,139 games, 129,506 of our cards in the first 13 plies, 653 graded good at 30+ cp; the old check had called 550 of them book, the repaired check (opening_mastery.known_line_covers: the whole sequence, candidate included, must sit inside a line the theory file holds) keeps 25, Check 2 (named opening, first 8 plies) keeps 346, Check 3 keeps 11, and 267 are released -- all at plies 8-12, 153 of them 30-59 cp, 32 of them 100-120 cp, 40 with a caption that already called them a fault. The released cards join the population the 2026-10-28 why button was built for: the grade stands, the practical tier still softens the badge, and the player can ask. The frontend half of the same fix (moveSeverity.js gradeOf also reads caption_severity_word, so a card that SAYS mistake always offers the button) ships with it. See tests/test_book_move_gate.py. v238 (2026-10-29): the card's severity_canonical is the GATED tier, so the UI stops resurrecting grades the pipeline withdrew. The card ships two grades: `severity`, which passes five sanity gates, and `severity_canonical`, which was re-derived from raw cp_loss at the card dict and passed none. The UI prefers canonical whenever severity reads good (frontend/src/lib/moveSeverity.js gradeOf, added 2026-10-28 for the real case where practical softening files an inaccuracy under good), so best-move-equals-played, mate delivered, mate still forced, forced recapture and book move were each undone on the way to the screen. Traced live on game_74fdbd74c468 by intercepting compute_severity_for_move: m44 Qh1# is checkmate, the helper returns good/good with played_is_mate=True, and the card carried severity_canonical="blunder" -- the player is told they blundered on the move that won the game. m28 Nc4 is the engine's own top move, helper returns context/good with best==played, card carried "inaccuracy". The fix keeps the two kinds of gate apart: a sanity gate (the engine did not fault this move) moves canonical too, a presentation gate (practical softening, the rating-band adaptive suppression) deliberately does not, because reaching past it is that field's purpose. See tests/test_canonical_severity_respects_gates.py. v237 (2026-10-28): the board animates on a contradiction, not on every card. Mohit on the v236 rule, which fired wherever the caption named a better move: "if you show it on all moves, it might just irritate user". Measured, he is right -- 481 cards over 62 games, 7.8 a game, 18 of 61 cards in his own game, and 72.6% of them one ply long, which is a board that lurches for no reason. His rule is narrower and better: "a bigger piece is taking up a smaller defended piece and stockfish suggests it really as a top move". That capture loses material on the square, so the engine calling it best IS the signal; Nxe4 is the shape, a knight taking a pawn the c3 knight guards. _v5_tactic_trigger computes it on the board and ships as tactic_trigger on the card, and the review page gates on nothing else. 87 cards over 201 games, 0.43 a game, in 55 of 201 games. The negative control is his too: a first pass used "smaller piece" without the defended test and put "Qxa1 -- a1 has no defender, so you win a free rook" in front of him, which he rejected -- "this is exchanging queen, no tactic". Winning loose material is counting, not tactics. Known from the same measurement and NOT addressed here: only 14 of the 87 have a fork to draw, 44 of 87 are lines that never bring the material back, and the same recommendation repeats on consecutive cards when the player keeps missing it -- Nxh3+ fires at moves 19, 20 and 21 of one game, so the same line animates three times. All three are his call after he reviews on real games. See tests/test_tactic_trigger.py.
# v236 (2026-10-28): the board draws the fork; the "what if" button is gone. Mohit on what v235 shipped: "ik clearly asked you to build arrow, but you didn't do that, i dn't want a what if, obvoiulsy anybody can see that directly without you having that button". He is right on both counts. v235 widened the gate on a BUTTON -- a click that replayed the move and left the board somewhere else -- on a card whose move names are already clickable, so it was redundant as well as not an arrow. The button is removed. The real obstacle is geometric and is why I drifted: the card sits on fen_after, and the fork the caption names happens three plies later, so on the position he is looking at the pawn is still on d7 and an arrow from d5 would be drawn from an empty square -- the same wrong-board fault v234 fixed for the text. He chose, from three options, to have the board play the line itself. So on every card whose caption names a better move, the board replays that line a ply at a time -- ours amber then blue, theirs grey, the square a piece died on painted red -- draws the fork arrows on the frame the fork is true of, holds, and returns to his own position. It stops at the fork, or failing that at the deepest ply the caption names, because playing all eight says more than the card does and takes ten seconds to say it. forked_pair now returns the SQUARES with the names, and describe_line_steps puts them on the step as fork_targets, so the arrows and the sentence are one fact computed once on the board -- the frontend recomputes no chess. The bump is what puts fork_targets on the stored cards. Both searches look only at our own plies, which a test caught: in his own line "Nxe4" is both his move and their recapture, so a search over every ply stopped on theirs by a string collision and played a ply further than the card talks about -- the same two-plies-one-SAN trap already noted in move_bound_captures. A fork the opponent gets in our line is not drawn either. The frame builder lives in frontend/src/lib/bestLineFrames.js with 12 tests over his real card, including that the fork arrows appear on the d5 ply and on no earlier one. Subset regression 15 failed / 609 passed / 4 errors, failing ids identical to baseline. Still unfixed and unrelated: the 60-word cap dropped a whole 'Lesson:' sentence from a distilled:opp_luft card during the v235 deploy, and game_ec4 m15 prints its payoff sentence twice.
# v235 (2026-10-28): the caption names the move that makes the fork, not the one that collects it. Mohit, on the card v234 had just repaired: "does it also show arrow?" It did not, and the reason was worse than a missing arrow. The card stored best_move_arrows (f6->e4, with the FEN they are true of) and the only thing that draws them is the "See on board" button, gated on isMistake -- which listed blunder/mistake/inaccuracy while the engine grades FIVE tiers (severity.py:73). His card is graded `good` (33cp), so the button never rendered and the arrow we computed and stored reached nobody; `serious` matched nothing either, 54 cards per 60 games at a median 314cp lost. The gate is now the caption: if the text names the better move, the board can show it (+207 buttons per 60 games, all on cards whose text names an alternative; the 626 that name none stay silent). The helpers moved to frontend/src/lib/moveSeverity.js so they can be tested without standing up the board and the router. Second half: describe_line_steps had ALREADY worked his lesson out -- "d5. It forks the bishop and the knight." -- and stored it in line_steps.best on every card, where it renders only behind ?show_facts=1. The caption said "dxe4 wins the knight on e4": the move that cashes the fork in, never the move that makes it. That text could not be promoted as it stands, because the narrator's test is a double attack, not a win: graded against the engine's own lines over 300 games, of 263 forks by the card's side only 124 (47.1%) end with the mover up 100cp, 96 of those keep the forking piece (28 fork while the forker sits en prise), and 75 land by ply 2 -- ply 0 is 36 and ply 2 is 39, while ply 4 and 6 are 21 cards needing the opponent to play on for three more turns. So 188 of the 263 sentences we already compute would be a lesson the board refuses, and _line_fork_payoff returns only the ones it backs. The fork test itself now lives once, in caption_facts.forked_pair, called by the narrator and the why-builder, because the same question asked of the same line must not get two answers. Three instruments failed before these numbers were trustworthy and each failed silently: the first walked line_steps, which caps at 8 plies, and so graded Mohit's own card FLAT one ply before exd4 won the pawn; the second joined cards to move_evaluations on fen_before, missed, and graded forks on squares the walk never reached; the third is the one whose control passes. Measured on the cards: 4 captions changed of 3,895, every one verify pass->pass, no rule moved, 23 recoveries before and after, 0 over the word cap, and all four hand-checked on their own boards (+100, +600, +600, +100cp). The last-resort branch, which speaks only where every other branch abstained, adds 2 reasons per 60 games -- not the 32 I first estimated: 20 of 22 available fork facts already had a why, and a card-level regex had miscounted them as silent. Known and unfixed: game_ec4 m15 prints its payoff sentence twice ("...wins the rook on f8. it wins the rook on f8."), which predates this change. Subset regression 15 failed / 608 passed / 4 errors against 15 / 596 / 4 on a clean HEAD worktree, failing ids identical. See tests/test_line_fork_payoff.py and frontend/src/lib/moveSeverity.test.js.
# v234 (2026-10-28): a claim about the better move is checked on the board it is made from. Mohit asked what e5c65b26 had bought him, since his Nxe4 card still read "it moves into the middle". Measuring that honestly found a different bug, and it was live: _verify_and_recover_caption audits the caption against fen_after -- what the player sees -- which is right for "your queen on a7" and wrong the moment the played move captured on the same square the better move would have, because the player's own piece is standing on the target by then. "Ndxf2 was a small mistake. Ngxf2 was better -- it takes the pawn on f2" was rejected as "f2 has a knight, not a pawn", and Ngxf2 does take the pawn on f2. Measured over 60 games on the stored rows as they ship: 23 rejections, 4 of them this shape, every one a free-capture lesson replaced by a bare severity line. The proof is ply-bound and lives once in narrator_claim_verifier, because the same claim is judged at THREE gates -- content_correctness_audit here, narrator verify_caption from the VERIFY_SOFTENED gate (called WITHOUT strict_v2, so the hatch did not exist there at all), and _stage4_verify(strict_v2=True). Fixing only the first moved collapses 24 -> 20 while the sentence still reached no card. The negative control is why any of it is safe: the obvious fix, reusing _stored_capture_claims, cleared "bxc6+ was better -- it takes the pawn on c6", which is FALSE -- bxc6+ is en passant, it takes on c5 and only LANDS on c6, and the pair had reached that allow-set from a later Nxc6. A claim is checked against the ply it belongs to. move_bound_captures keys on (san, piece, square) so the fork trick also lands: "dxe4 wins the knight on e4", where Nxe4 takes a PAWN and the knight is the one the recapture puts there. _check_free is scoped too, because the first version of the fix made a card WORSE: clearing the square claim let a caption reach gate 3, where the closing principle "look for a free piece to take" was read as a claim that f5 is free. Measured on the cards rather than on the audit calls -- the first instrument recorded the verdict upstream of the clearing step and reported "unchanged" for a fix the tests prove works. 10 captions changed over 3,804, about 7 better, 2 lateral, 1 thinner (Bh5, where the softened floor had the better sentence). 30 tests, 6 negative controls. Limits: move_bound_captures admits the same SAN at two plies, so "Nxe4 takes the knight on e4" would clear although the user's Nxe4 took the pawn; the strict_v2 union is left alone. The bump is what re-renders them. See tests/test_best_move_capture_claim_board.py.
# v233 (2026-10-24): plain English, for a ten-year-old. Mohit on the rendered card "Opponent's e6 is an inaccuracy. Play h4 - it heads for h5, hitting their pawn on g6. They missed Bg7 - it is what their pawn step was for": "very very very difficult english, it needs to be simplest like a 10 year old can understand". He was right and most of it was mine. Measured first: "undefended" appears in 51% of stored LLM captions and "material" in 16%, and 22 of R12_blunder.json's 114 authored variants used a word a child does not own -- counted on VISIBLE text, after stripping {placeholders}, because an earlier scan matched "tempo" inside {attack_with_tempo_piece} and inflated the list to 28. Changed: the 4 severity_phrases ("is an inaccuracy" -> "was a small mistake"), the 4 opponent variants ("Opponent's e6" -> "Your opponent played e6. That..."), 22 variants rewritten ("undefended" -> "nothing is guarding it", "recaptures" -> "takes back", "loses material" -> "gives up more than it wins"), my own three cascade phrases and three lessons, and llm_caption now bans those words outright. `_extract_caption_severity_word` accepts BOTH wordings, because it parses text already stored and the Lab badge derives its colour from it. The card now reads "Your opponent played e6. That was a small mistake. Play h4 - it sets up h5 to attack their pawn on g6. They missed Bg7 - it is why their pawn went to g6." Zero regressions: 14 failures before and after, identical set. The bump is what re-renders them.
# v232 (2026-10-24): "Play h4." now says why. The other half of the same card. The cascade asks `_recommended_move_why` for every recommended reply, and h4 hits nothing, checks nothing and develops nothing, so every branch abstained and the card commanded a move with no reason -- what Mohit has objected to since the Bxe2 card. `move_purposes.pawn_storm_why` answers it from the same geometry as the detector: "Play h4 -- it heads for h5, hitting their pawn on g6." A second bug sat behind it: the append at game_decryption_v5_service only fired when the caption ENDED with "Play h4.", and the say-better backstop appends after that sentence, so the why was computed and thrown away on exactly the cards it was written for. It now inserts wherever the sentence sits, under the word cap. Bumped again rather than riding v231: v231 is already live, so a view would have stamped the half-fix at 231 and never re-rendered. The whole card now reads "Opponent's e6 is an inaccuracy. Play h4 -- it heads for h5, hitting their pawn on g6. They missed Bg7 -- it is what their pawn step was for." See tests/test_prepares_the_pawn_storm.py.
# v231 (2026-10-24): the idea behind the pawn step, not its side effect. Mohit on a card reading "Opponent's e6 is an inaccuracy. Play h4. They missed Bg7 -- it brings a new piece into the game": "lessons are pathetic. generally when you play g3, idea is to play bg7, right?" Right, and every claim on that card was engine-true at depth 16 (e6 costs Black 54cp, Bg7 is the engine's move, h4 is White's) -- what was wrong is that "brings a new piece into the game" is a HARDCODED string at caption_facts.py:9706, returned by `_recommended_move_why`'s `develop` branch. That function is a second, independent answer to "why is this move good" and the record carries no llm_caption at all, so nothing in move_purposes reached the card. The geometry now lives once, behind `move_purposes.develop_why`, and the cascade calls it: "They missed Bg7 -- it is what their pawn step was for." Three new facts feed both paths -- bishop_to_the_square_the_pawn_left (the idea; the destination is always the square the pawn vacated, so g6->Bg7, b6->Bb7, g3->Bg2, b3->Bb2 share one lesson and the banned word "fianchetto" is never needed), develops_against_a_target (the consequence, 67 cards) and prepares_the_pawn_storm (h4 so h5 hits g6, 21 cards). Measured over 3,875 fault cards: 5 now say "is what X pawn step was for", 21 "comes out hitting X on Y", 119 still get the generic phrase because they develop and point at nothing. The bump is what re-renders them -- routes/coach.py:930 regenerates when the stored version is behind. See tests/test_bishop_to_the_square_the_pawn_left.py.
# v230 (2026-10-21): a payoff we cannot draw must not erase one we can. Mohit on move 21 Kd1 of 8c491e16 -- "this is a clear fork between king and knight by queen" and "i clearly remember it was drawn before but our code changes, somehow removed it". Both true: a worktree at 8dc27745^ drew three arrows on that card (a3->a1, d1->e2, darkred a1->d4 -- the fork), and HEAD drew none. The chooser did not change its taste, it gained REACH: 12-ply re-analysis made the line long enough that find_line_payoff could see Nxh1 at index 10 winning a rook (net +600) and prefer it over the fork at index 2 (+300), since it ranks by net. Index 10 is past the 8-arrow budget, the `payoff >= max_arrows` guard fired, and the card drew nothing. The guard is right -- half a plan whose payoff cannot be shown is worse than the arrow it displaces -- but it treated "the best payoff is out of reach" as "there is no payoff". It now re-asks the same chooser over the drawable prefix and uses that, so 8dc27745's ranking is untouched. Measured over 1,500 games on user mistakes with a 9+ ply line: 7,097 lines, 4,522 drew before, 4,701 after -- 179 restored, 0 lost. The bump is what re-renders them. See tests/test_arrow_payoff_falls_back_in_budget.py.


# The played-move punishment line shown on "Show me on the board".
# 8 plies at the UI's 2-second pacing is ~16s -- long enough to carry a
# full liquidation, short enough that nobody stops watching.
PUNISHMENT_LINE_MAX_PLIES = 8


def punishment_line_end(
    pv_after_played: list, hang_square: Optional[str] = None
) -> Optional[int]:
    """How many plies of the punishment line actually ARE the punishment.

    Mohit 2026-09-26, on a one-move blunder that played out nine moves:
    "this straight up is one move blunder, our detector would have fired here
    and should have stopped directly on the first move."

    He was right that it should stop and wrong that a detector was stopping
    it: nothing was. The line is [played] + pv_after_played[:8], a fixed
    slice, so every stored line came out exactly 9 moves long whatever the
    mistake was -- measured 19 of 19 in the corpus.

    Two rules, in order of how much they know:

      1. The hang detector named a square. The punishment is complete the
         moment something captures on it -- after Nf4, that is Bxf4+, ply 1.
         Everything after is the game continuing, not the knight being lost.

      2. No detector fact. Fall back to the last capture in the line, which
         is where a forced sequence of trades finishes. This keeps the case
         the fixed slice was built for: eb189840 move 8 loses a pawn over
         seven forced captures and needs all of them.

    Returns an index into pv_after_played (inclusive), or None to keep the
    caller's existing behaviour -- a positional punishment with no capture
    and no hang has no honest stopping point, and guessing one would cut a
    line in the middle of the idea.
    """
    if not pv_after_played:
        return None

    if hang_square:
        target = str(hang_square).strip().lower()
        for idx, san in enumerate(pv_after_played):
            token = str(san or "").strip().rstrip("+#!?")
            if "x" in token and token.lower().endswith(target):
                return idx

    last_capture = None
    for idx, san in enumerate(pv_after_played):
        if "x" in str(san or ""):
            last_capture = idx
    return last_capture


# Same floor the punishment arrows use, so board and words agree on
# what counts as a mistake worth drawing.
PUNISHMENT_LINE_MIN_CP = 100

# Stockfish path

# ── V5 caption pipeline feature flag ────────────────────────────────────
# When True, every move record also carries new fields produced by the
# extractor→rules→renderer pipeline (caption, rule_name, caption_arrows,
# caption_highlight_squares, caption_facts_primary_reason). Legacy fields
# (narrative, plan, future_moves, highlight_squares) remain in place so
# reviewers can compare side-by-side. Disable by setting env to "0".
# Per docs/caption_pipeline_design.md.
CAPTION_V5_PIPELINE_ENABLED = os.environ.get("CAPTION_V5_PIPELINE_ENABLED", "1") not in ("0", "false", "False", "")

# v100 FINAL: V5 service now calls build_move_teaching_decision() —
# all 12 A-helpers + render + suppression + cue-pick + v78 fallback
# + promotion ladder + tier classification run inside the central
# layer. Only compute_severity_for_move stays imported separately
# because V5 applies its own book-move / best-equals / rating-band
# downgrades to `severity` BEFORE the central call (which then
# accepts the downgraded value via severity_override).
try:
    from services.caption_pipeline import (
        compute_severity_for_move as _compute_severity_for_move,
        build_move_teaching_decision as _build_move_teaching_decision,
        build_candidate_comparison as _build_candidate_comparison,
        MoveInputs as _CaptionMoveInputs,
        CrossMoveState as _CaptionCrossMoveState,
    )
except Exception as _caption_import_exc:  # pragma: no cover — defensive
    _compute_severity_for_move = None
    _build_move_teaching_decision = None
    _build_candidate_comparison = None
    _CaptionMoveInputs = None
    _CaptionCrossMoveState = None
    logger.warning(f"[caption_v5] import failed; pipeline disabled: {_caption_import_exc}")
    CAPTION_V5_PIPELINE_ENABLED = False

try:
    from services.exact_endgame_service import (
        ExactEndgameEvidence as _ExactEndgameEvidence,
        exact_endgame_review_enabled as _exact_endgame_review_enabled,
        probe_configured_fathom,
    )
except Exception as _exact_endgame_import_exc:  # pragma: no cover - defensive
    _ExactEndgameEvidence = None
    _exact_endgame_review_enabled = None
    probe_configured_fathom = None
    logger.warning(
        f"[exact_endgame] import failed; exact review disabled: {_exact_endgame_import_exc}"
    )

try:
    from services.human_behavior_engine import MoveContext as _HumanMoveContext
    from services.human_policy_runtime import (
        HumanPolicyEvidence as _HumanPolicyEvidence,
        derive_human_policy_evidence as _derive_human_policy_evidence,
        human_policy_evidence_matches_context as _human_policy_matches_context,
        human_policy_evidence_enabled as _human_policy_evidence_enabled,
    )
except Exception as _human_policy_import_exc:  # pragma: no cover - defensive
    _HumanMoveContext = None
    _HumanPolicyEvidence = None
    _derive_human_policy_evidence = None
    _human_policy_matches_context = None
    _human_policy_evidence_enabled = None
    logger.warning(
        f"[human_policy] import failed; evidence disabled: {_human_policy_import_exc}"
    )

# Trap recognition (named opening traps from data/traps.json). Stateful:
# fires on setup-completing move and again on each move that follows the
# authored trap_line. Pure Python, no engine call.
try:
    from services.trap_recognition import detect_trap_setup, match_trap_line_step
except Exception as _trap_import_exc:  # pragma: no cover — defensive
    detect_trap_setup = None
    match_trap_line_step = None
    logger.warning(f"[trap] import failed; trap layer disabled: {_trap_import_exc}")

# Opening curriculum lookup (data/opening_curriculum.json). Matches the
# moving side's played-move prefix against setup_order. Returns name +
# summary + golden_rules when on-book ≥ 3 setup moves.
try:
    from services.opening_lookup import match_opening_for_mover
except Exception as _opening_import_exc:  # pragma: no cover — defensive
    match_opening_for_mover = None
    logger.warning(f"[opening] import failed; opening layer disabled: {_opening_import_exc}")

# Load theory data
THEORY_DIR = os.path.join(os.path.dirname(__file__), "..", "data", "theory")
COACHING_DIR = os.path.join(os.path.dirname(__file__), "..", "data", "coaching")


def _load_json_safe(filepath: str) -> dict:
    try:
        with open(filepath, "r") as f:
            data = json.load(f)
            data.pop("_meta", None)
            return data
    except Exception as e:
        logger.warning(f"Could not load {filepath}: {e}")
        return {}


# Cache for theory data
_THEORY_CACHE = {}

def get_theory_data(key: str) -> dict:
    global _THEORY_CACHE
    if key not in _THEORY_CACHE:
        if key == "endgame_principles":
            _THEORY_CACHE[key] = _load_json_safe(os.path.join(THEORY_DIR, "endgame_principles.json"))
        elif key == "opening_mistakes":
            _THEORY_CACHE[key] = _load_json_safe(os.path.join(THEORY_DIR, "opening_mistakes.json"))
        elif key == "tactical_patterns":
            _THEORY_CACHE[key] = _load_json_safe(os.path.join(THEORY_DIR, "tactical_patterns.json"))
        elif key == "positional_rules":
            _THEORY_CACHE[key] = _load_json_safe(os.path.join(THEORY_DIR, "positional_rules.json"))
        elif key == "opening_plans":
            # Load from unified source (opening_curriculum.json)
            try:
                from services.opening_unified_source import get_unified_source
                source = get_unified_source()
                _THEORY_CACHE[key] = source.get_opening_plans()
            except Exception as e:
                logger.warning(f"Could not load opening plans from unified source: {e}")
                _THEORY_CACHE[key] = {}
    return _THEORY_CACHE.get(key, {})


# ─── DATA CLASSES ───────────────────────────────────────────────────

@dataclass
class CandidateMove:
    """A candidate move with its strategic idea."""
    move_san: str                # The move in SAN notation
    idea: str                    # The strategic idea/plan behind this move
    move_type: str               # "counter_attack" | "prophylactic" | "development" | "central" | "tactical"


@dataclass
class ChessPlan:
    """A transferable chess plan (not just moves)."""
    goal: str                    # What we're trying to achieve
    current_problem: str         # Why current move doesn't achieve it
    consequence: str             # What happens after (the future)
    better_approach: str         # What to do instead (summary)
    transferable_learning: str   # The concept that applies to many games
    concept_id: str              # Unique ID for tracking acknowledgment
    concept_type: str            # "opening" | "endgame" | "tactical" | "positional"
    candidate_moves: List[Dict] = field(default_factory=list)  # Multiple alternatives with ideas


@dataclass
class MoveCoaching:
    """Complete coaching for a single move."""
    # Identification
    move_number: int
    move_san: str
    is_user_move: bool
    is_white: bool
    fen_before: str
    fen_after: str
    phase: str  # opening/middlegame/endgame
    
    # Evaluation
    cp_loss: int
    eval_before: Optional[int]
    eval_after: Optional[int]
    best_move_san: Optional[str]
    severity: str  # good/inaccuracy/mistake/blunder/context
    
    # The Coaching (V5)
    narrative: str              # Simple, 1200-friendly explanation
    plan: Optional[ChessPlan]   # The transferable plan
    
    # For clickable UI
    future_moves: List[str]     # PV moves to show on board
    highlight_squares: List[str]  # Key squares to highlight
    
    # Theory connection
    theory_match: Optional[Dict]  # Matched theory pattern
    needs_acknowledgment: bool    # Show "I understand" button
    already_acknowledged: bool    # User already knows this
    acknowledgment_prompt: Optional[str]  # Message about understanding
    
    # For opponent moves
    your_plan_now: Optional[str]  # What user should do after this
    
    # Tracking
    is_best_move: bool           # Did user play the best move?
    concept_applied: Optional[str]  # What concept user demonstrated


# ─── PHASE DETECTION ─────────────────────────────────────────────────

def detect_phase(board: chess.Board, move_number: int) -> str:
    """Detect game phase based on material and move number."""
    piece_count = len(board.piece_map())
    queens = len(board.pieces(chess.QUEEN, chess.WHITE)) + len(board.pieces(chess.QUEEN, chess.BLACK))
    
    if move_number <= 10 and piece_count >= 28:
        return "opening"
    if move_number <= 15 and piece_count >= 24:
        return "opening"
    if queens == 0 or piece_count <= 12:
        return "endgame"
    if piece_count <= 18:
        return "endgame"
    return "middlegame"


def get_piece_name(piece: chess.Piece) -> str:
    names = {
        chess.PAWN: "pawn", chess.KNIGHT: "knight", chess.BISHOP: "bishop",
        chess.ROOK: "rook", chess.QUEEN: "queen", chess.KING: "king"
    }
    return names.get(piece.piece_type, "piece")


# ─── OPENING DETECTION ───────────────────────────────────────────────

def detect_opening_from_pgn(pgn: str) -> Tuple[Optional[str], Optional[str]]:
    """Extract opening name and ECO code from PGN headers."""
    opening_name = None
    eco_code = None
    
    eco_match = re.search(r'\[ECO\s+"([^"]+)"\]', pgn)
    if eco_match:
        eco_code = eco_match.group(1)
    
    opening_match = re.search(r'\[Opening\s+"([^"]+)"\]', pgn)
    if opening_match:
        opening_name = opening_match.group(1)
    
    if not opening_name:
        eco_url_match = re.search(r'\[ECOUrl\s+"[^"]*openings/([^"]+)"\]', pgn)
        if eco_url_match:
            opening_name = eco_url_match.group(1).replace("-", " ").title()
    
    return opening_name, eco_code


def get_opening_data(eco_code: Optional[str], opening_name: Optional[str]) -> dict:
    """Get opening-specific plans and ideas."""
    opening_plans = get_theory_data("opening_plans")
    if not opening_plans:
        return opening_plans.get("default", {})
    
    # Match by ECO code
    if eco_code:
        eco_prefix = eco_code[:2] if len(eco_code) >= 2 else eco_code
        for key, data in opening_plans.items():
            if key.startswith("_"):
                continue
            prefixes = data.get("eco_prefix", [])
            if eco_code in prefixes or eco_prefix in [p[:2] for p in prefixes]:
                return data
    
    # Match by name
    if opening_name:
        name_lower = opening_name.lower()
        for key, data in opening_plans.items():
            if key.startswith("_"):
                continue
            if key.replace("_", " ") in name_lower or data.get("name", "").lower() in name_lower:
                return data
    
    return opening_plans.get("default", {})


# ─── OPENING BOOK MOVE DETECTION ─────────────────────────────────────

# Known opening responses that Stockfish may score poorly but are completely valid theory.
# Maps FEN position prefix -> set of valid SAN moves in that position.
# We only need to track positions where Stockfish might disagree with theory.
KNOWN_OPENING_RESPONSES = None  # Will be built dynamically using python-chess

def _san_history(board: chess.Board) -> List[str]:
    """The moves on this board's stack as SAN, replayed from the board's OWN
    start. Three replays here began from `chess.Board()`, the standard start,
    which is wrong for a game with a FEN tag (lichess "From Position",
    Chess960): the first SAN is then taken on the wrong board and the whole
    list is garbage or raises. `board.root()` is the position the stack
    started from."""
    replay = board.root()
    out: List[str] = []
    for past in board.move_stack:
        out.append(replay.san(past))
        replay.push(past)
    return out


def is_book_opening_move(board: chess.Board, move_san: str, move_index: int,
                         opening_name: Optional[str] = None, cp_loss: int = 0,
                         move_history: Optional[List[str]] = None) -> bool:
    """
    Check if a user's move is a known opening book move that shouldn't be
    flagged as an inaccuracy, even if Stockfish slightly prefers another line.

    Returns True if the move is a recognized opening response.

    move_history: optional list of SAN moves played up to (not including)
        the candidate move. When provided, the opening-detection check uses
        it directly. When None, falls back to board.move_stack (which is
        empty if board was built from a raw FEN). Audit scripts that
        reconstruct from FEN should pass move_history explicitly.
    """
    # Only applies to early game (first 12 half-moves)
    if move_index > 12:
        return False
    
    # If cp_loss is very high (>120), it's genuinely bad even for an opening
    if cp_loss > 120:
        return False
    
    # --- Check 1: the move sits inside a line the theory file knows ---
    # Reconstruct the played sequence + the candidate move and ask
    # services.opening_mastery whether a known line covers the WHOLE
    # sequence, candidate included. Until 2026-11-05 this asked the
    # detector only, and the detector names an opening from a fixed
    # prefix (e4 d5 is already "Scandinavian"), so every move after that
    # prefix, at any cost up to the 120 cp bar above, was "book": 6.Be2 in
    # 5e68fc88 lost 113 cp to Bxf3, the grade was withdrawn to good here,
    # the caption still said "was a mistake", and the card had no why
    # button. Nb5 in the same position passed the old check too. The
    # detector needs two moves, so move 1 (idx 0/1) falls through to
    # Check 2 below.
    try:
        from services.opening_mastery import known_line_covers
        # Prefer explicit move_history when caller provides it (audit
        # scripts reconstructing from FEN). Fall back to board.move_stack
        # (production path where board was built incrementally).
        if move_history is not None:
            prior_sans = list(move_history)
        else:
            prior_sans = _san_history(board)
        full_sequence = prior_sans + [move_san]
        if known_line_covers(full_sequence):
            return True
    except Exception:
        pass

    # --- Check 2: Move-1 sanity (detector needs >=2 moves to classify) ---
    # Any standard first move by white is book. Any standard first
    # response by black to a recognised first move is book.
    _STANDARD_FIRST_WHITE_MOVES = {
        "e4", "d4", "c4", "Nf3", "g3", "b3", "f4", "e3", "d3", "b4", "Nc3",
    }
    _STANDARD_FIRST_BLACK_RESPONSES = {
        "e5", "c5", "e6", "c6", "d5", "d6", "Nf6", "Nc6", "g6", "b6", "a6", "f5",
    }
    if move_index == 0 and move_san in _STANDARD_FIRST_WHITE_MOVES:
        return True
    if move_index == 1 and move_san in _STANDARD_FIRST_BLACK_RESPONSES:
        return True
    
    # --- Check 2: If opening was detected, trust early moves ---
    # If the game eventually reaches a recognized opening (e.g., Scandinavian),
    # the moves that got us there were book moves
    if opening_name and move_index < 8:
        return True
    
    # --- Check 3: Common early-game developing moves with small cp_loss ---
    # In the first few moves, natural developing moves shouldn't be flagged
    if move_index <= 6 and cp_loss < 60:
        # Check if it's a natural developing move
        try:
            move = board.parse_san(move_san)
            piece = board.piece_at(move.from_square)
            if piece:
                # Knight/Bishop development, castling, central pawn pushes
                if piece.piece_type in (chess.KNIGHT, chess.BISHOP):
                    return True
                if piece.piece_type == chess.KING and board.is_castling(move):
                    return True
                if piece.piece_type == chess.PAWN:
                    # Central or semi-central pawn moves
                    to_file = chess.square_file(move.to_square)
                    if to_file in (2, 3, 4, 5):  # c, d, e, f files
                        return True
        except Exception:
            pass
    
    return False


# ─── PLAN EXTRACTION ─────────────────────────────────────────────────

def extract_plan_from_pv(
    board: chess.Board,
    played_move: chess.Move,
    best_move: Optional[str],
    pv_after_played: List[str],
    pv_after_best: List[str],
    phase: str,
    opening_data: dict,
    cp_loss: int,
    eco_code: Optional[str] = None,
    stockfish_candidates: Optional[List[Dict]] = None
) -> Optional[ChessPlan]:
    """
    Extract a PLAN from the Stockfish PV (not just moves).
    
    This is the core innovation of V5 - turning engine analysis into
    transferable chess understanding.
    """
    if cp_loss < 30:
        return None  # Good moves don't need a plan explanation
    
    played_san = board.san(played_move)
    
    # ─── MATE BLUNDER CHECK ──────────────────────────────
    # If this move allows checkmate, everything else is irrelevant.
    #
    # The trigger condition (cp_loss >= 5000 OR PV-has-"#") is too
    # eager — fb_ca616e985bf8 fired "Bb6 allows checkmate" on a 50-pawn
    # eval swing where no forced mate actually existed (white's
    # position was already losing; Bb6 made it more losing without a
    # real mate threat). Verify the mate claim with a deeper engine
    # search before emitting "allows checkmate."
    mate_trigger = (
        cp_loss >= 5000
        or (pv_after_played and any("#" in m for m in pv_after_played[:4]))
    )
    if mate_trigger:
        board_after = board.copy()
        board_after.push(played_move)

        # Verify the mate claim against the engine. losing_side is the
        # player whose move is accused (the side whose turn it WAS in
        # `board`, before played_move).
        mate_confirmed = True
        try:
            from services.threat_verifier import (
                verifier_engine,
                position_allows_forced_mate,
            )
            # Borrowed for this check and handed straight back; see
            # verifier_engine's docstring for the singleton it replaces.
            with verifier_engine() as engine:
                if engine is not None:
                    mate_confirmed = position_allows_forced_mate(
                        fen_after_played_move=board_after.fen(),
                        losing_side=board.turn,
                        engine=engine,
                    )
        except Exception as exc:
            logger.debug(f"[V5] mate verifier skipped: {exc}")

        if mate_confirmed:
            consequence = _describe_consequence(pv_after_played, board_after) if pv_after_played else "This allows a forced checkmate."
            return ChessPlan(
                goal="Avoid checkmate",
                current_problem=f"{played_san} allows checkmate.",
                consequence=consequence,
                better_approach=f"{best_move} stops the checkmate and keeps the game going." if best_move else "You needed to block the checkmate threat first.",
                transferable_learning="Before every move, check: can my opponent give checkmate? If yes, stop that before doing anything else.",
                concept_id="king_safety_mate_threat",
                concept_type="tactical"
            )
        # Mate not confirmed — fall through to the regular plan-
        # extraction path so the caption describes the actual eval
        # swing (material loss, positional collapse) instead of
        # claiming a checkmate that doesn't exist.
    
    # Create a board with the user's move played (for consequence analysis)
    board_after_move = board.copy()
    board_after_move.push(played_move)
    
    # Try opening theory tree first (more comprehensive)
    try:
        from services.opening_theory_tree_service import get_mistake_from_theory
        
        theory_mistake = get_mistake_from_theory(eco_code, played_san, board.fen())
        if theory_mistake:
            return ChessPlan(
                goal="Follow opening principles",
                current_problem=theory_mistake.get("why_bad", f"{played_san} is a theoretical mistake"),
                consequence=theory_mistake.get("consequence", _describe_consequence(pv_after_played, board_after_move)),
                better_approach=f"{theory_mistake.get('better_move', best_move)} is better" if theory_mistake.get('better_move') else (f"{best_move} was better" if best_move else ""),
                transferable_learning=theory_mistake.get("learning", ""),
                concept_id=f"theory_{theory_mistake.get('position_name', 'unknown').lower().replace(' ', '_').replace(':', '_')}",
                concept_type="opening"
            )
    except ImportError:
        pass
    except Exception as e:
        logger.warning(f"Theory tree lookup failed: {e}")
    
    # Try to match opening theory from legacy data
    opening_mistakes = get_theory_data("opening_mistakes")
    for pattern_id, pattern in opening_mistakes.items():
        if not isinstance(pattern, dict) or not pattern.get("fen_pattern"):
            continue
        
        try:
            pattern_board = chess.Board(pattern["fen_pattern"])
            if board.board_fen() == pattern_board.board_fen():
                bad_move = pattern.get("bad_move", "").lower().replace("+", "").replace("#", "")
                if played_san.lower().replace("+", "").replace("#", "") == bad_move:
                    return ChessPlan(
                        goal="Control the center and develop safely",
                        current_problem=pattern.get("why_bad", f"{played_san} is premature here"),
                        consequence=_describe_consequence(pv_after_played, board_after_move),
                        better_approach=f"{pattern.get('good_move', best_move)} — {pattern.get('why_good', 'keeps the position solid')}",
                        transferable_learning=pattern.get("rule", ""),
                        concept_id=pattern_id,
                        concept_type="opening"
                    )
        except Exception:
            continue
    
    # Try endgame principles
    if phase == "endgame":
        endgame_plan = _match_endgame_principle(board_after_move, played_move, best_move, pv_after_played)
        if endgame_plan:
            return endgame_plan
    
    # Try tactical patterns
    tactical_plan = _detect_tactical_issue(board_after_move, played_move, pv_after_played, cp_loss, played_san)
    if tactical_plan:
        return tactical_plan
    
    # Get the piece type for generic plan
    piece_type = board.piece_at(played_move.from_square).piece_type if board.piece_at(played_move.from_square) else None
    
    # Generic positional plan - now with Stockfish candidate moves!
    return _generate_generic_plan(
        board_after_move, played_san, piece_type, played_move.to_square,
        best_move, pv_after_played, cp_loss,
        board_before=board, played_move=played_move,
        stockfish_candidates=stockfish_candidates
    )


def _describe_consequence(pv: List[str], board: chess.Board) -> str:
    """
    Describe what SPECIFICALLY happens in the PV.
    
    Priority:
    1. Checkmate in PV → "Checkmate"
    2. Material loss in PV (walk the moves, find captures) → "Your knight gets taken"
    3. Static analysis (undefended pieces) → fallback
    """
    if not pv:
        return "Something's not right here!"
    
    sim = board.copy()
    user_color = not board.turn  # User just moved, so opponent is to move
    first_move_san = pv[0]
    
    # ─── 1. CHECKMATE CHECK ──────────────────────────────
    if "#" in first_move_san:
        return f"After {first_move_san}, it's checkmate. Game over."
    
    try:
        first_move = sim.parse_san(first_move_san)
        sim.push(first_move)
        if sim.is_checkmate():
            return f"After {first_move_san}, it's checkmate. Game over."
        
        # Check mate in PV (2-3 moves)
        sim2 = sim.copy()
        for pv_san in pv[1:4]:
            try:
                if "#" in pv_san:
                    return f"After {first_move_san}, forced checkmate follows within a few moves."
                pm = sim2.parse_san(pv_san)
                sim2.push(pm)
                if sim2.is_checkmate():
                    return f"After {first_move_san}, forced checkmate follows within a few moves."
            except Exception:
                break
    except Exception:
        pass
    
    # ─── 2. WALK THE PV — find material loss (most accurate) ───
    sim = board.copy()
    for i, san in enumerate(pv[:5]):
        try:
            move = sim.parse_san(san)
            
            if sim.is_capture(move):
                captured = sim.piece_at(move.to_square)
                if captured:
                    captured_name = _get_fun_piece_name(captured)
                    sq_name = chess.square_name(move.to_square)
                    
                    if captured.color == user_color and captured.piece_type != chess.PAWN:
                        # User loses a piece — this is the key consequence
                        # Explain the forcing sequence
                        if i == 0:
                            return f"After {san}, your {captured_name} on {sq_name} gets captured!"
                        elif i >= 2:
                            # There's a forcing sequence leading to this
                            sequence = " ".join(pv[:i+1])
                            # Check if there was a check forcing the defense
                            check_move = None
                            for j in range(i):
                                if "+" in pv[j]:
                                    check_move = pv[j]
                                    break
                            if check_move:
                                return f"After {check_move}, you're forced to deal with the check, and then {san} wins your {captured_name}!"
                            else:
                                return f"After {sequence}, your {captured_name} on {sq_name} gets taken!"
                        else:
                            return f"After {pv[0]}, your {captured_name} on {sq_name} gets captured!"
                    
                    elif captured.color == user_color and captured.piece_type == chess.PAWN:
                        # Pawn loss — note but keep looking for bigger losses
                        pass
            
            sim.push(move)
        except Exception:
            break
    
    # ─── 3. STATIC ANALYSIS — undefended pieces (fallback) ───
    sim = board.copy()
    problems = []
    
    try:
        first_move = sim.parse_san(first_move_san)
        sim.push(first_move)
        
        # Check for checks first
        if sim.is_check():
            problems.append("your King gets checked! Gotta deal with that first!")
        
        # Check user pieces for new attacks
        for sq in chess.SQUARES:
            piece = sim.piece_at(sq)
            if piece and piece.color == user_color and piece.piece_type != chess.PAWN:
                attackers = list(sim.attackers(not user_color, sq))
                defenders = list(sim.attackers(user_color, sq))
                
                if attackers and not defenders:
                    piece_name = _get_fun_piece_name(piece)
                    sq_name = chess.square_name(sq)
                    problems.append(f"your {piece_name} on {sq_name} is hanging with no defenders!")
                    break
                elif attackers and len(attackers) > len(defenders):
                    piece_name = _get_fun_piece_name(piece)
                    sq_name = chess.square_name(sq)
                    problems.append(f"your {piece_name} on {sq_name} is outnumbered - {len(attackers)} vs {len(defenders)}!")
                    break
        
        # If no piece issues, check pawns
        if not problems:
            for sq in chess.SQUARES:
                piece = sim.piece_at(sq)
                if piece and piece.color == user_color and piece.piece_type == chess.PAWN:
                    attackers = list(sim.attackers(not user_color, sq))
                    defenders = list(sim.attackers(user_color, sq))
                    if attackers and not defenders:
                        sq_name = chess.square_name(sq)
                        problems.append(f"your pawn on {sq_name} is undefended!")
                        break
    except Exception:
        pass
    
    if not problems:
        problems = _analyze_positional_weakness(board, user_color)
    
    if problems:
        return f"After {first_move_san}, {problems[0]}"
    
    return f"After {first_move_san}, your opponent gains space and activity. You'll need to defend!"


def _analyze_positional_weakness(board: chess.Board, user_color: bool) -> List[str]:
    """
    Find positional weaknesses when no tactical issues are found.
    Returns a list of specific problems.
    """
    problems = []
    
    # Check for center control issues
    center_squares = [chess.D4, chess.D5, chess.E4, chess.E5]
    user_center_control = 0
    opp_center_control = 0
    
    for sq in center_squares:
        user_attackers = len(list(board.attackers(user_color, sq)))
        opp_attackers = len(list(board.attackers(not user_color, sq)))
        user_center_control += user_attackers
        opp_center_control += opp_attackers
    
    if opp_center_control > user_center_control + 3:
        problems.append("your opponent has more pieces aimed at the center (d4, d5, e4, e5). This gives their pieces better squares to go to.")
    
    # Check for development issues (pieces still on back rank)
    undeveloped = 0
    back_rank_squares = [chess.B1, chess.C1, chess.F1, chess.G1] if user_color == chess.WHITE else [chess.B8, chess.C8, chess.F8, chess.G8]
    for sq in back_rank_squares:
        piece = board.piece_at(sq)
        if piece and piece.color == user_color and piece.piece_type in [chess.KNIGHT, chess.BISHOP]:
            undeveloped += 1
    
    if undeveloped >= 2:
        problems.append(f"you still have {undeveloped} pieces on the back rank that haven't moved. Get your knights and bishops out before attacking.")
    
    # Check for king safety (castling rights)
    if user_color == chess.WHITE:
        if not board.has_kingside_castling_rights(chess.WHITE) and not board.has_queenside_castling_rights(chess.WHITE):
            king_sq = board.king(chess.WHITE)
            if king_sq and chess.square_file(king_sq) in [3, 4]:  # King still in center
                problems.append("your king is stuck in the center and can't castle anymore. It's exposed to attacks.")
    else:
        if not board.has_kingside_castling_rights(chess.BLACK) and not board.has_queenside_castling_rights(chess.BLACK):
            king_sq = board.king(chess.BLACK)
            if king_sq and chess.square_file(king_sq) in [3, 4]:
                problems.append("your king is stuck in the center and can't castle anymore. It's exposed to attacks.")
    
    # Check for weak pawns
    for sq in chess.SQUARES:
        piece = board.piece_at(sq)
        if piece and piece.color == user_color and piece.piece_type == chess.PAWN:
            # Check if pawn is isolated
            file = chess.square_file(sq)
            has_neighbor = False
            for neighbor_file in [file - 1, file + 1]:
                if 0 <= neighbor_file <= 7:
                    for rank in range(8):
                        neighbor_sq = chess.square(neighbor_file, rank)
                        neighbor_piece = board.piece_at(neighbor_sq)
                        if neighbor_piece and neighbor_piece.color == user_color and neighbor_piece.piece_type == chess.PAWN:
                            has_neighbor = True
                            break
            
            if not has_neighbor:
                sq_name = chess.square_name(sq)
                attackers = list(board.attackers(not user_color, sq))
                if attackers:
                    problems.append(f"your isolated pawn on {sq_name} is a target!")
                    break
    
    return problems


def _is_move_safe(board: chess.Board, move_san: str, user_color: bool) -> bool:
    """
    Check if a move is SAFE - doesn't hang the moving piece.
    
    A move is unsafe if:
    1. The piece lands on a square attacked by a lower-value piece
    2. The piece is a Queen/Rook and lands where it can be taken
    3. The piece becomes hanging (attacked with insufficient defense)
    """
    try:
        move = board.parse_san(move_san)
    except Exception:
        return False
    
    piece = board.piece_at(move.from_square)
    if not piece:
        return False
    
    # Simulate the move
    sim = board.copy()
    sim.push(move)
    
    to_square = move.to_square
    piece_value = _piece_value(piece)
    
    # Check if the piece is now attacked
    attackers = list(sim.attackers(not user_color, to_square))
    
    if not attackers:
        return True  # Not attacked = safe
    
    # Get defenders (excluding the piece itself)
    defenders = list(sim.attackers(user_color, to_square))
    
    # For each attacker, check if it's a bad trade
    min_attacker_value = float('inf')
    for attacker_sq in attackers:
        attacker = sim.piece_at(attacker_sq)
        if attacker:
            attacker_value = _piece_value(attacker)
            min_attacker_value = min(min_attacker_value, attacker_value)
    
    # If the cheapest attacker is worth less than our piece, it's a bad trade
    # Unless we have enough defenders to make it safe
    if min_attacker_value < piece_value:
        # Simple heuristic: if attacker is worth less AND we don't have more defenders than attackers
        if len(defenders) <= len(attackers):
            return False  # Losing material!
    
    # For Queen: be VERY careful - any attack is dangerous
    if piece.piece_type == chess.QUEEN:
        # Queen is attacked - check if we can recapture profitably
        if len(attackers) > 0 and len(defenders) < len(attackers):
            return False
        # If attacked by something worth less than queen (anything except another queen)
        if min_attacker_value < piece_value:
            return False
    
    # For Rook: careful about minor pieces
    if piece.piece_type == chess.ROOK:
        if min_attacker_value <= 3:  # Bishop or knight value
            if len(defenders) < len(attackers):
                return False
    
    return True


def _analyze_candidate_moves(
    board_before: chess.Board,
    played_move: chess.Move,
    best_move_san: Optional[str],
    user_color: bool,
    stockfish_candidates: Optional[List[Dict]] = None
) -> List[Dict]:
    """
    Analyze candidate moves from Stockfish and explain the IDEA behind each.
    
    Uses STOCKFISH multi-PV data if available, otherwise falls back to best_move only.
    This ensures we only suggest moves that are actually GOOD.
    
    Each move gets categorized and explained:
    - counter_attack: Creates threats, gains initiative  
    - prophylactic: Prevents opponent's plan
    - development: Gets pieces into the game
    - central: Controls key squares
    - tactical: Wins material or creates threats
    """
    candidates = []
    played_san = board_before.san(played_move)
    
    # Use Stockfish candidates if available
    if stockfish_candidates:
        for sf_candidate in stockfish_candidates:
            move_san = sf_candidate.get("move")
            if move_san == played_san:
                continue  # Skip the move that was actually played
            
            # Get the idea behind this Stockfish-approved move
            idea = _explain_move_idea(board_before, move_san, user_color)
            
            if idea:
                candidates.append({
                    "move": move_san,
                    "idea": idea["explanation"],
                    "type": idea["type"],
                    "is_best": sf_candidate.get("is_best", False),
                    "eval_cp": sf_candidate.get("eval_cp")
                })
            else:
                # Fallback explanation if our heuristics don't match
                candidates.append({
                    "move": move_san,
                    "idea": f"{move_san} is a strong move here according to the engine",
                    "type": "engine_choice",
                    "is_best": sf_candidate.get("is_best", False),
                    "eval_cp": sf_candidate.get("eval_cp")
                })
    
    # If no Stockfish candidates, use just the best move
    elif best_move_san:
        idea = _explain_move_idea(board_before, best_move_san, user_color)
        if idea:
            candidates.append({
                "move": best_move_san,
                "idea": idea["explanation"],
                "type": idea["type"],
                "is_best": True
            })
        else:
            candidates.append({
                "move": best_move_san,
                "idea": f"{best_move_san} was the best move here",
                "type": "engine_choice",
                "is_best": True
            })
    
    return candidates[:3]


def _explain_move_idea(board: chess.Board, move_san: str, user_color: bool) -> Optional[Dict]:
    """
    Explain the strategic idea behind a specific move.
    Returns the idea type, explanation, and a quality score.
    """
    try:
        move = board.parse_san(move_san)
    except Exception:
        return None
    
    piece = board.piece_at(move.from_square)
    if not piece:
        return None
    
    sim = board.copy()
    sim.push(move)
    
    to_sq = move.to_square
    to_file = chess.square_file(to_sq)
    to_rank = chess.square_rank(to_sq)
    
    # Check different move ideas
    ideas = []
    
    # 1. COUNTER-ATTACK: Does this move create a threat?
    threats_created = []
    for sq in chess.SQUARES:
        opp_piece = sim.piece_at(sq)
        if opp_piece and opp_piece.color != user_color:
            if sim.is_attacked_by(user_color, sq):
                # Was it attacked before?
                if not board.is_attacked_by(user_color, sq):
                    threats_created.append(_get_fun_piece_name(opp_piece))
    
    if threats_created:
        target = threats_created[0]
        ideas.append({
            "type": "counter_attack",
            "explanation": f"{move_san} attacks their {target} - forces them to respond!",
            "score": 8 if "Queen" in target or "Tower" in target else 5
        })
    
    # 2. PROPHYLACTIC: Does this move prevent an opponent threat?
    # Check if move blocks or prevents an attack
    if piece.piece_type == chess.PAWN:
        # Check for moves like a6/h6 that prevent piece invasions
        # a6 prevents Bb5 or Nb5, h6 prevents Bg5 or Ng5
        prophylactic_targets = {
            # Black pawns preventing White pieces
            chess.A6: [(chess.B5, "Bb5"), (chess.B5, "Nb5")],
            chess.H6: [(chess.G5, "Bg5"), (chess.G5, "Ng5")],
            chess.A3: [(chess.B4, "Bb4"), (chess.B4, "Nb4")],
            chess.H3: [(chess.G4, "Bg4"), (chess.G4, "Ng4")],
            # White pawns preventing Black pieces
            chess.A3: [(chess.B4, "Bb4"), (chess.B4, "Nb4")],
            chess.H3: [(chess.G4, "Bg4"), (chess.G4, "Ng4")],
        }
        
        if to_sq in prophylactic_targets:
            for target_sq, piece_name in prophylactic_targets[to_sq]:
                # Check if opponent could have played this move
                opp_color = not user_color
                for opp_move in board.legal_moves:
                    if opp_move.to_square == target_sq:
                        opp_piece = board.piece_at(opp_move.from_square)
                        if opp_piece and opp_piece.color == opp_color:
                            ideas.append({
                                "type": "prophylactic",
                                "explanation": f"{move_san} stops {piece_name} - no invasion allowed!",
                                "score": 5
                            })
                            break
        
        # Generic prophylactic check for pawn moves on the wings
        if to_file in [0, 7]:  # a or h pawn
            # Check if this stops a knight/bishop invasion to b5/g5
            invasion_squares = []
            if user_color == chess.BLACK:
                invasion_squares = [chess.B5, chess.G5] if to_file == 0 else [chess.G5, chess.B5]
            else:
                invasion_squares = [chess.B4, chess.G4] if to_file == 0 else [chess.G4, chess.B4]
            
            for inv_sq in invasion_squares:
                if board.is_attacked_by(not user_color, inv_sq):
                    ideas.append({
                        "type": "prophylactic",
                        "explanation": f"{move_san} prevents their piece from invading {chess.square_name(inv_sq)}",
                        "score": 4
                    })
                    break
        
        # Check if pawn stops piece from coming to a square
        blocked_squares = [to_sq + 8, to_sq + 9, to_sq + 7] if user_color == chess.WHITE else [to_sq - 8, to_sq - 9, to_sq - 7]
        for bsq in blocked_squares:
            if 0 <= bsq < 64 and board.is_attacked_by(not user_color, bsq):
                ideas.append({
                    "type": "prophylactic",
                    "explanation": f"{move_san} blocks their piece from reaching {chess.square_name(bsq)}",
                    "score": 3
                })
                break
    
    # 3. DEVELOPMENT: Is this developing a piece?
    if piece.piece_type in [chess.KNIGHT, chess.BISHOP]:
        back_rank = 0 if user_color == chess.WHITE else 7
        if chess.square_rank(move.from_square) == back_rank:
            # Check if it's going to a good square
            center_distance = abs(to_file - 3.5) + abs(to_rank - 3.5)
            if center_distance < 3:
                ideas.append({
                    "type": "development",
                    "explanation": f"{move_san} develops with a purpose - aims at the center",
                    "score": 6
                })
            else:
                ideas.append({
                    "type": "development",
                    "explanation": f"{move_san} develops a piece toward the center",
                    "score": 4
                })
    
    # 4. CENTRAL CONTROL: Does this move improve center control?
    center_squares = [chess.D4, chess.D5, chess.E4, chess.E5]
    if to_sq in center_squares:
        if piece.piece_type == chess.PAWN:
            # Distinguish first central push (d2-d4) from break (d3-d4).
            # Both land on d4 but they're different ideas: the first
            # OCCUPIES the center; the second CHALLENGES the opposing
            # pawn that already contests the center. Same words for both
            # produces nonsense like "puts your pawn in the center" when
            # the pawn was already on d3.
            from_rank = chess.square_rank(move.from_square)
            is_first_push = (
                (user_color == chess.WHITE and from_rank == 1)
                or (user_color == chess.BLACK and from_rank == 6)
            )
            if is_first_push:
                ideas.append({
                    "type": "central",
                    "explanation": f"{move_san} puts your pawn in the center where it controls the most squares",
                    "score": 7,
                })
            else:
                # Identify the enemy pawn this break now attacks, if any.
                attacked_pawn_sq = None
                for atk_sq in sim.attacks(to_sq):
                    p = sim.piece_at(atk_sq)
                    if p and p.color != user_color and p.piece_type == chess.PAWN:
                        attacked_pawn_sq = atk_sq
                        break
                if attacked_pawn_sq is not None:
                    ideas.append({
                        "type": "central",
                        "explanation": f"{move_san} strikes at their pawn on {chess.square_name(attacked_pawn_sq)} and opens the center",
                        "score": 7,
                    })
                else:
                    ideas.append({
                        "type": "central",
                        "explanation": f"{move_san} pushes forward in the center and opens lines",
                        "score": 7,
                    })
        else:
            placed_name = chess.piece_name(piece.piece_type)
            ideas.append({
                "type": "central",
                "explanation": f"{move_san} puts your {placed_name} in the center where it controls the most squares",
                "score": 7,
            })
    elif piece.piece_type == chess.PAWN and to_file in [3, 4]:  # d or e file
        ideas.append({
            "type": "central",
            "explanation": f"{move_san} fights for central space",
            "score": 5
        })
    
    # 5. CASTLING: King safety
    if board.is_castling(move):
        ideas.append({
            "type": "king_safety",
            "explanation": f"{move_san} castles your king to safety and connects your rooks",
            "score": 7
        })
    
    # 6. TACTICAL: Check or capture
    if sim.is_check():
        ideas.append({
            "type": "tactical",
            "explanation": f"{move_san} gives check — your opponent must respond to this first",
            "score": 6
        })
    
    if board.is_capture(move):
        captured = board.piece_at(move.to_square)
        if captured:
            attacker_value = _piece_value(piece)
            captured_value = _piece_value(captured)
            captured_name = _get_fun_piece_name(captured)
            attacker_name = _get_fun_piece_name(piece)
            to_sq_name = chess.square_name(move.to_square)
            if captured_value > attacker_value:
                ideas.append({
                    "type": "tactical",
                    "explanation": f"{move_san} takes their {captured_name} on {to_sq_name} with your {attacker_name} — winning material",
                    "score": 9
                })
            elif captured_value == attacker_value:
                # Equal trade — explain WHY it might be good (removes a defender, etc.)
                sim_after = board.copy()
                sim_after.push(move)
                # Check if this creates new threats
                new_threats = []
                for sq in chess.SQUARES:
                    target = sim_after.piece_at(sq)
                    if target and target.color != piece.color and target.piece_type not in (chess.PAWN, chess.KING):
                        if sim_after.is_attacked_by(piece.color, sq) and not board.is_attacked_by(piece.color, sq):
                            new_threats.append(f"{_get_fun_piece_name(target)} on {chess.square_name(sq)}")
                if new_threats:
                    ideas.append({
                        "type": "tactical",
                        "explanation": f"{move_san} trades {attacker_name} for their {captured_name} and reveals an attack on their {new_threats[0]}",
                        "score": 9
                    })
                else:
                    ideas.append({
                        "type": "tactical",
                        "explanation": f"{move_san} captures their {captured_name} on {to_sq_name}",
                        "score": 7
                    })
    
    # Return the best idea for this move
    if ideas:
        ideas.sort(key=lambda x: x["score"], reverse=True)
        return ideas[0]
    
    return None




def _match_endgame_principle(
    board: chess.Board,
    played_move: chess.Move,
    best_move: Optional[str],
    pv: List[str]
) -> Optional[ChessPlan]:
    """Match position to endgame principles."""
    endgame_principles = get_theory_data("endgame_principles")
    
    # Count material to classify endgame type
    pieces = {}
    for color_name, color in [("white", chess.WHITE), ("black", chess.BLACK)]:
        for piece_name, piece_type in [("Q", chess.QUEEN), ("R", chess.ROOK), ("B", chess.BISHOP), ("N", chess.KNIGHT), ("P", chess.PAWN)]:
            pieces[f"{color_name}_{piece_name}"] = len(board.pieces(piece_type, color))
    
    total = sum(v for k, v in pieces.items())
    has_rook = (pieces["white_R"] + pieces["black_R"]) > 0
    has_pawn = (pieces["white_P"] + pieces["black_P"]) > 0
    
    # Rook endgame
    if has_rook and total <= 6:
        for key, principle in endgame_principles.items():
            if principle.get("pattern_type") == "rook_endgame":
                return ChessPlan(
                    goal=principle.get("key_rule", "Activate your rook"),
                    current_problem=principle.get("common_mistake", "Passive play"),
                    consequence=_describe_consequence(pv, board),
                    better_approach=principle.get("correct_technique", ""),
                    transferable_learning=principle.get("rule", ""),
                    concept_id=key,
                    concept_type="endgame"
                )
    
    # King and pawn
    if has_pawn and total <= 3:
        for key, principle in endgame_principles.items():
            if principle.get("pattern_type") == "KP_vs_K":
                return ChessPlan(
                    goal=principle.get("key_rule", "Get your king in front of the pawn"),
                    current_problem=principle.get("common_mistake", "Pushing the pawn too early"),
                    consequence=_describe_consequence(pv, board),
                    better_approach=principle.get("correct_technique", ""),
                    transferable_learning=principle.get("rule", ""),
                    concept_id=key,
                    concept_type="endgame"
                )
    
    return None


def _detect_tactical_issue(
    board_after: chess.Board,
    played_move: chess.Move,
    pv: List[str],
    cp_loss: int,
    played_san: str
) -> Optional[ChessPlan]:
    """Detect if the move allows a tactical pattern."""
    if cp_loss < 100:
        return None
    
    tactical_patterns = get_theory_data("tactical_patterns")
    
    # Board already has the move played
    sim = board_after.copy()
    user_color = not board_after.turn  # The user just moved
    
    if pv:
        try:
            opp_response = sim.parse_san(pv[0])
            
            # Check for fork
            if sim.piece_at(opp_response.from_square):
                if sim.piece_at(opp_response.from_square).piece_type == chess.KNIGHT:
                    # Check if THIS SPECIFIC knight attacks multiple pieces after moving
                    sim2 = sim.copy()
                    sim2.push(opp_response)
                    knight_landing = opp_response.to_square
                    # Only check squares attacked by THIS knight (not all opponent pieces)
                    knight_attacks = sim2.attacks(knight_landing)
                    attacked = []
                    attacked_values = []
                    for sq in knight_attacks:
                        piece = sim2.piece_at(sq)
                        if piece and piece.color == user_color and piece.piece_type != chess.PAWN:
                            piece_name = _get_fun_piece_name(piece)
                            attacked.append(piece_name)
                            attacked_values.append(_piece_value(piece))

                    # Fork detected if attacking 2+ valuable pieces (total value >= 5)
                    if len(attacked) >= 2 and sum(attacked_values) >= 5:
                        attacked_with_values = list(zip(attacked, attacked_values))
                        attacked_with_values.sort(key=lambda x: x[1], reverse=True)
                        piece1 = attacked_with_values[0][0]
                        piece2 = attacked_with_values[1][0]

                        return ChessPlan(
                            goal="Avoid knight forks",
                            current_problem=f"{played_san} allows a knight fork — their knight can attack two of your pieces at once.",
                            consequence=f"After {pv[0]}, their knight attacks your {piece1} and {piece2}. You can only save one.",
                            better_approach=f"Before playing {played_san}, check: can a knight jump to a square that attacks two of my pieces?",
                            transferable_learning=f"A knight fork happens when one knight attacks two valuable pieces at once. You lose one of them. Always check if your {piece1} and {piece2} can both be reached by one knight jump.",
                            concept_id="knight_fork",
                            concept_type="tactical"
                        )
            
            # Check for back rank issues — ONLY if:
            # 1. It's middlegame or later (move > 20)
            # 2. King is actually on the back rank
            # 3. The check is from a rook or queen (not a minor piece)
            move_count = board_after.fullmove_number or (len(sim.move_stack) // 2)
            checking_piece = sim.piece_at(opp_response.from_square) if opp_response else None
            is_heavy_piece_check = checking_piece and checking_piece.piece_type in (chess.ROOK, chess.QUEEN)
            if sim.is_check() and move_count > 20 and is_heavy_piece_check:
                king_sq = sim.king(user_color)
                if king_sq and chess.square_rank(king_sq) in [0, 7]:
                    pattern = tactical_patterns.get("back_rank_weakness", {})
                    return ChessPlan(
                        goal="Protect your back rank",
                        current_problem=f"{played_san} leaves your back rank weak. Your king has no escape square.",
                        consequence=f"After {pv[0]}, your opponent threatens checkmate on the back rank.",
                        better_approach="Push h3 or g3 to give your king an escape square before this becomes a problem.",
                        transferable_learning=pattern.get("rule", "If your king is on the back rank with no escape square, a rook or queen can checkmate you. Push one pawn (h3 or g3) to create a way out."),
                        concept_id="back_rank_weakness",
                        concept_type="tactical"
                    )
        except Exception:
            pass
    
    return None


def _generate_generic_plan(
    board_after: chess.Board,
    played_san: str,
    piece_type: Optional[int],
    to_square: int,
    best_move: Optional[str],
    pv_after_played: List[str],
    cp_loss: int,
    board_before: Optional[chess.Board] = None,
    played_move: Optional[chess.Move] = None,
    stockfish_candidates: Optional[List[Dict]] = None
) -> ChessPlan:
    """
    Generate a plan with FUN language, SPECIFIC consequences, and STOCKFISH candidate moves.
    
    Key improvement: Uses Stockfish multi-PV for candidate moves (not pattern matching).
    """
    
    # Analyze what went wrong SPECIFICALLY
    consequence = _describe_consequence(pv_after_played, board_after)
    
    # Get candidate moves with their ideas - NOW FROM STOCKFISH!
    candidate_moves = []
    if board_before and played_move:
        user_color = board_before.turn
        candidate_moves = _analyze_candidate_moves(
            board_before, played_move, best_move, user_color,
            stockfish_candidates=stockfish_candidates
        )
    
    # Build a rich "better approach" from candidates
    better_approach = _format_better_approach(candidate_moves, best_move)
    
    # Determine transferable learning based on the candidate types
    transferable_learning = _derive_transferable_learning(candidate_moves, piece_type, to_square)
    
    # ── Build concrete, board-specific explanation ──
    sq_name = chess.square_name(to_square)

    if piece_type == chess.KNIGHT:
        if chess.square_file(to_square) in [0, 7] or chess.square_rank(to_square) in [0, 7]:
            return ChessPlan(
                goal="Keep your knight active",
                current_problem=f"{played_san} puts your knight on the edge of the board where it only controls a few squares.",
                consequence=consequence,
                better_approach=better_approach or f"{best_move} keeps the knight near the center where it controls more squares.",
                transferable_learning=transferable_learning or "A knight on the edge controls 2-4 squares. In the center it controls 8. Always prefer central squares for knights.",
                concept_id="knight_on_rim",
                concept_type="positional",
                candidate_moves=candidate_moves
            )
        else:
            return ChessPlan(
                goal="Make your knight do something",
                current_problem=f"{played_san} moves your knight but it doesn't attack anything or defend anything important.",
                consequence=consequence,
                better_approach=better_approach or f"{best_move} was better here.",
                transferable_learning=transferable_learning or "Before moving a piece, ask: what will it attack or defend from the new square?",
                concept_id="piece_without_purpose",
                concept_type="positional",
                candidate_moves=candidate_moves
            )

    elif piece_type == chess.BISHOP:
        # Before defaulting to "blocked diagonal", check what the bishop
        # ACTUALLY does on its new square. If it attacks a high-value
        # enemy piece, the move is tactical, not positional — name the
        # attack target. Source bug: fb_1dbdb06502eb (Bg4 attacks queen
        # but caption said "pawns block its diagonal" — wrong reason).
        bishop_target_phrase = None
        try:
            opp_color = not board_after.turn  # bishop just moved, so it
                                              # belongs to side that just moved
            attacked_pieces = []
            for attacked_sq in board_after.attacks(to_square):
                p = board_after.piece_at(attacked_sq)
                if (
                    p
                    and p.color != opp_color
                    and p.piece_type != chess.PAWN
                    and p.piece_type != chess.KING  # checks are not "attacks on pieces" in this template
                ):
                    attacked_pieces.append((p, attacked_sq))
            # Prefer queens, then rooks, then minor pieces.
            attacked_pieces.sort(key=lambda x: -_piece_value(x[0]))
            if attacked_pieces:
                target_piece, target_sq = attacked_pieces[0]
                target_name = get_piece_name(target_piece)
                target_sq_name = chess.square_name(target_sq)
                bishop_target_phrase = (
                    f"{played_san} attacks their {target_name} on {target_sq_name}, "
                    f"but it's still a mistake here — see what comes next."
                )
        except Exception:
            bishop_target_phrase = None

        if bishop_target_phrase:
            return ChessPlan(
                goal="Make your move count tactically",
                current_problem=bishop_target_phrase,
                consequence=consequence,
                better_approach=better_approach or (f"{best_move} was better." if best_move else ""),
                transferable_learning=transferable_learning or "Attacking a piece isn't always good — check whether your opponent has a strong reply that punishes the attacker.",
                concept_id="bishop_tactical_attack",
                concept_type="tactical",
                candidate_moves=candidate_moves
            )

        return ChessPlan(
            goal="Keep your bishop on an open diagonal",
            current_problem=f"{played_san} puts your bishop where pawns block its diagonal. It can't do much from {sq_name}.",
            consequence=consequence,
            better_approach=better_approach or f"{best_move} gives the bishop a longer diagonal with more targets.",
            transferable_learning=transferable_learning or "Bishops are strongest on long, open diagonals. If your own pawns block it, look for a better diagonal.",
            concept_id="blocked_bishop",
            concept_type="positional",
            candidate_moves=candidate_moves
        )

    elif piece_type == chess.PAWN:
        return ChessPlan(
            goal="Be careful with pawn moves",
            current_problem=f"{played_san} pushes a pawn that can't come back. This weakens the squares around it.",
            consequence=consequence,
            better_approach=better_approach or f"{best_move} was safer.",
            transferable_learning=transferable_learning or "Pawns can never move backwards. Every pawn push creates squares that can't be defended by pawns anymore.",
            concept_id="premature_pawn",
            concept_type="positional",
            candidate_moves=candidate_moves
        )

    else:
        return ChessPlan(
            goal="Check what your opponent can do",
            current_problem=f"{played_san} has a problem — look at what your opponent can do next.",
            consequence=consequence,
            better_approach=better_approach or f"{best_move} was the better move here.",
            transferable_learning=transferable_learning or "Before every move, ask yourself: what can my opponent do after this? Check for captures, checks, and threats.",
            concept_id="generic_mistake",
            concept_type="general",
            candidate_moves=candidate_moves
        )


def _format_better_approach(candidates: List[Dict], best_move: Optional[str]) -> str:
    """
    Format the candidate moves into a readable "better approach" string.
    Shows the main idea, not just the move.
    """
    if not candidates:
        return f"{best_move} was better" if best_move else ""
    
    # Get the best move's idea
    best_candidate = candidates[0] if candidates else None
    if best_candidate:
        return best_candidate.get("idea", f"{best_move} was better")
    
    return f"{best_move} was better" if best_move else ""


def _derive_transferable_learning(
    candidates: List[Dict],
    piece_type: Optional[int],
    to_square: int
) -> str:
    """
    Derive a transferable learning from the candidate moves.
    This teaches the PATTERN, not just the move.
    """
    if not candidates:
        return ""
    
    # Analyze the types of good moves available
    move_types = [c.get("type", "") for c in candidates]
    
    # If there was a counter-attack available
    if "counter_attack" in move_types:
        return "When your opponent attacks, don't just defend. Look for your own threat that's even stronger."

    if "prophylactic" in move_types:
        return "Ask: what does my opponent want to do next? If you can stop their plan first, you take control."

    if "development" in move_types:
        return "Bring your pieces out to squares where they point at the center or at your opponent's weak spots."

    if "central" in move_types:
        return "Pieces in the center control more squares. A knight on e4 is much stronger than a knight on a3."

    if len(set(move_types)) >= 2:
        return "There were several good moves here. When you have choices, pick the one that improves your worst-placed piece."
    
    return ""


# ─── OPPONENT MOVE ANALYSIS ──────────────────────────────────────────

def analyze_opponent_move(
    board: chess.Board,
    move: chess.Move,
    eval_before: Optional[int],
    eval_after: Optional[int],
    pv_after: List[str],
    user_color: str,
    move_history_san: Optional[List[str]] = None,
    full_move_number: Optional[int] = None,
) -> Tuple[str, Optional[str], List[str]]:
    """
    Analyze opponent's move from USER's perspective with EDUCATIONAL depth.
    
    When opponent makes a mistake, we explain:
    1. WHAT they weakened (specific squares, diagonals, pieces)
    2. HOW to punish it (best move and why)
    3. THE PATTERN to remember
    
    Returns: (narrative, your_plan_now, highlight_squares)
    """
    board.san(move)
    
    # Calculate eval swing from user's perspective
    eval_swing = 0
    if eval_before is not None and eval_after is not None:
        if user_color == "white":
            eval_swing = eval_after - eval_before
        else:
            eval_swing = eval_before - eval_after
    
    highlight_squares = []
    your_plan_now = None
    
    # Simulate the position after opponent's move
    sim = board.copy()
    sim.push(move)
    user_is_white = (user_color == "white")
    
    # Get the best response from PV
    best_response = pv_after[0] if pv_after else None
    
    # Opponent made a significant mistake (100+ centipawns swing)
    if eval_swing >= 100:
        narrative, your_plan_now, highlight_squares = _analyze_opponent_mistake(
            board, move, sim, eval_swing, best_response, user_is_white, pv_after
        )
    
    # Opponent played a normal move
    elif abs(eval_swing) < 50:
        narrative, your_plan_now = _explain_opponent_move_with_context(
            board, move, user_color, pv_after,
            move_history_san=move_history_san,
            full_move_number=full_move_number,
        )
    
    # Small inaccuracy (50-100 cp)
    else:
        narrative, your_plan_now, highlight_squares = _analyze_opponent_slip(
            board, move, sim, eval_swing, best_response, user_is_white
        )
    
    return narrative, your_plan_now, highlight_squares


def _analyze_opponent_mistake(
    board_before: chess.Board,
    move: chess.Move,
    board_after: chess.Board,
    eval_swing: int,
    best_response: Optional[str],
    user_is_white: bool,
    pv_after: List[str]
) -> Tuple[str, str, List[str]]:
    """
    Deeply analyze opponent's mistake to create educational content.
    
    Looks for:
    - Weakened squares (especially around their king)
    - Hanging pieces
    - Tactical vulnerabilities (pins, forks, discoveries)
    - Pawn structure damage
    """
    move_san = board_before.san(move)
    highlight_squares = []
    
    # What type of mistake was this?
    piece_moved = board_before.piece_at(move.from_square)
    is_pawn_move = piece_moved and piece_moved.piece_type == chess.PAWN
    to_sq = move.to_square
    to_file = chess.square_file(to_sq)
    to_rank = chess.square_rank(to_sq)
    
    # ─── 1. CHECK FOR HANGING PIECES ───
    hanging_pieces = _find_hanging_pieces(board_after, not user_is_white)
    if hanging_pieces:
        piece_info = hanging_pieces[0]
        highlight_squares = [piece_info["square"]]
        
        if best_response:
            narrative = f"{move_san} leaves their {piece_info['name']} on {piece_info['square']} undefended! {best_response} wins it."
            your_plan_now = f"Capture the hanging {piece_info['name']} with {best_response}!"
        else:
            narrative = f"{move_san} leaves their {piece_info['name']} on {piece_info['square']} hanging!"
            your_plan_now = f"Take the free {piece_info['name']}!"
        
        return narrative, your_plan_now, highlight_squares
    
    # ─── 2. CHECK FOR WEAKENED KING POSITION ───
    opp_king_sq = board_after.king(not user_is_white)
    if opp_king_sq and is_pawn_move:
        king_file = chess.square_file(opp_king_sq)
        king_rank = chess.square_rank(opp_king_sq)
        
        # Did they weaken squares near their king?
        if abs(to_file - king_file) <= 2 and abs(to_rank - king_rank) <= 2:
            weakened = _find_weakened_squares_near_king(board_before, board_after, opp_king_sq, user_is_white)
            if weakened:
                highlight_squares = weakened[:3]
                sq_names = ", ".join(weakened[:2])
                
                if best_response:
                    # Try to explain what best_response does
                    response_explanation = _explain_response_idea(board_after, best_response, user_is_white, weakened)
                    narrative = f"{move_san} weakens the squares {sq_names} around their king. {response_explanation}"
                    your_plan_now = f"Target {sq_names} — their king's defenses are compromised!"
                else:
                    narrative = f"{move_san} creates holes on {sq_names}. Their king is exposed!"
                    your_plan_now = f"Attack the weak squares: {sq_names}"
                
                return narrative, your_plan_now, highlight_squares
    
    # ─── 3. CHECK FOR TACTICAL VULNERABILITIES ───
    # Look for pins, forks, discoveries that are now possible
    tactics = _find_tactical_opportunities(board_after, user_is_white)
    if tactics:
        tactic = tactics[0]
        highlight_squares = tactic.get("squares", [])
        
        if best_response:
            narrative = f"{move_san} allows {tactic['type']}! {best_response} {tactic['description']}"
        else:
            narrative = f"{move_san} allows a {tactic['type']}! {tactic['description']}"
        your_plan_now = tactic.get("plan", "Look for the tactic!")
        
        return narrative, your_plan_now, highlight_squares
    
    # ─── 4. CHECK FOR PIECE ACTIVITY LOSS ───
    if piece_moved:
        activity_issue = _check_piece_activity_loss(board_before, board_after, move, not user_is_white)
        if activity_issue:
            if best_response:
                narrative = f"{move_san} {activity_issue['problem']}. {best_response} takes advantage — {activity_issue['exploitation']}."
            else:
                narrative = f"{move_san} {activity_issue['problem']}."
            your_plan_now = activity_issue.get("plan", "Exploit their passive piece!")
            return narrative, your_plan_now, highlight_squares
    
    # ─── 5. FALLBACK: Explain based on best response ───
    if best_response:
        response_idea = _explain_response_idea(board_after, best_response, user_is_white, [])
        if response_idea and "Unknown" not in response_idea:
            narrative = f"{move_san} is a mistake. {response_idea}"
            your_plan_now = f"Play {best_response}!"
            return narrative, your_plan_now, highlight_squares
    
    # Last resort severity tier — don't translate centipawn swing
    # to a literal pawn count. Eval shift includes positional collapse
    # / king exposure / tempo, not just material (Mohit 2026-05-19).
    if eval_swing >= 400:
        narrative = f"{move_san} is a major mistake."
    elif eval_swing >= 250:
        narrative = f"{move_san} is a serious mistake."
    else:
        narrative = f"{move_san} is a mistake."
    your_plan_now = "Look for the best continuation."
    
    return narrative, your_plan_now, highlight_squares


def _analyze_opponent_slip(
    board_before: chess.Board,
    move: chess.Move,
    board_after: chess.Board,
    eval_swing: int,
    best_response: Optional[str],
    user_is_white: bool
) -> Tuple[str, str, List[str]]:
    """Analyze a small opponent inaccuracy (50-100 cp)."""
    move_san = board_before.san(move)
    highlight_squares = []
    
    if best_response:
        response_idea = _explain_response_idea(board_after, best_response, user_is_white, [])
        if response_idea and "Unknown" not in response_idea:
            narrative = f"{move_san} is slightly passive. {response_idea}"
            your_plan_now = f"{best_response} improves your position."
            return narrative, your_plan_now, highlight_squares
    
    pawn_swing = eval_swing / 100
    narrative = f"{move_san} gives you a small edge (+{pawn_swing:.1f})."
    your_plan_now = "You're slightly better — keep up the pressure!"
    
    return narrative, your_plan_now, highlight_squares


def _find_hanging_pieces(board: chess.Board, color: bool) -> List[Dict]:
    """Find pieces that are attacked but not defended."""
    hanging = []
    
    for sq in chess.SQUARES:
        piece = board.piece_at(sq)
        if piece and piece.color == color and piece.piece_type != chess.KING:
            attackers = list(board.attackers(not color, sq))
            defenders = list(board.attackers(color, sq))
            
            if attackers and not defenders:
                hanging.append({
                    "square": chess.square_name(sq),
                    "name": get_piece_name(piece),
                    "value": _piece_value(piece)
                })
    
    # Sort by value (most valuable first)
    hanging.sort(key=lambda x: x["value"], reverse=True)
    return hanging


def _find_weakened_squares_near_king(
    board_before: chess.Board,
    board_after: chess.Board,
    king_sq: int,
    user_is_white: bool
) -> List[str]:
    """Find squares near the king that became weaker after the move."""
    weakened = []
    king_file = chess.square_file(king_sq)
    king_rank = chess.square_rank(king_sq)
    
    # Check squares in the king's vicinity
    for df in [-1, 0, 1]:
        for dr in [-1, 0, 1]:
            if df == 0 and dr == 0:
                continue
            
            f = king_file + df
            r = king_rank + dr
            if 0 <= f <= 7 and 0 <= r <= 7:
                sq = chess.square(f, r)
                
                # Check if this square was defended before but not after
                defenders_before = len(list(board_before.attackers(not user_is_white, sq)))
                defenders_after = len(list(board_after.attackers(not user_is_white, sq)))
                
                # Also check if we can now attack it
                our_attackers = len(list(board_after.attackers(user_is_white, sq)))
                
                if defenders_after < defenders_before or (our_attackers > 0 and defenders_after == 0):
                    weakened.append(chess.square_name(sq))
    
    return weakened


def _find_tactical_opportunities(board: chess.Board, user_is_white: bool) -> List[Dict]:
    """Find tactical opportunities (forks, pins, etc.) in the position."""
    tactics = []
    
    # Check for knight fork opportunities
    for sq in chess.SQUARES:
        piece = board.piece_at(sq)
        if piece and piece.color == user_is_white and piece.piece_type == chess.KNIGHT:
            for target_sq in board.attacks(sq):
                target = board.piece_at(target_sq)
                if target and target.color != user_is_white:
                    # Check if moving the knight here creates a fork
                    for knight_move in board.legal_moves:
                        if knight_move.from_square == sq:
                            sim = board.copy()
                            sim.push(knight_move)
                            attacked = []
                            for attacked_sq in sim.attacks(knight_move.to_square):
                                attacked_piece = sim.piece_at(attacked_sq)
                                if attacked_piece and attacked_piece.color != user_is_white:
                                    if attacked_piece.piece_type in [chess.QUEEN, chess.ROOK, chess.KING]:
                                        attacked.append(attacked_piece)
                            
                            if len(attacked) >= 2:
                                tactics.append({
                                    "type": "knight fork",
                                    "squares": [chess.square_name(knight_move.to_square)],
                                    "description": "the knight forks two pieces.",
                                    "plan": f"Look for {board.san(knight_move)}."
                                })
                                return tactics
    
    return tactics


def _check_piece_activity_loss(
    board_before: chess.Board,
    board_after: chess.Board,
    move: chess.Move,
    piece_color: bool
) -> Optional[Dict]:
    """Check if the move made a piece less active."""
    piece = board_before.piece_at(move.from_square)
    if not piece:
        return None
    
    # Count controlled squares before and after
    attacks_before = len(list(board_before.attacks(move.from_square)))
    attacks_after = len(list(board_after.attacks(move.to_square)))
    
    if attacks_after < attacks_before - 2:
        piece_name = get_piece_name(piece)
        return {
            "problem": f"puts their {piece_name} on a passive square",
            "exploitation": "your pieces have more freedom now",
            "plan": "Take the center. Their piece can't stop you from there."
        }
    
    # Check if piece is now blocked
    if piece.piece_type == chess.BISHOP:
        # Check if bishop's diagonals are blocked by own pawns
        blocked_by_pawns = 0
        for diag_sq in board_after.attacks(move.to_square):
            blocker = board_after.piece_at(diag_sq)
            if blocker and blocker.color == piece_color and blocker.piece_type == chess.PAWN:
                blocked_by_pawns += 1
        
        if blocked_by_pawns >= 2:
            return {
                "problem": "blocks their own bishop behind pawns",
                "exploitation": "their bishop is buried — does nothing",
                "plan": "Your pieces are more active. Press your advantage."
            }
    
    return None


def _explain_response_idea(
    board: chess.Board,
    response_san: str,
    user_is_white: bool,
    weak_squares: List[str]
) -> str:
    """
    Explain what the best response achieves - EDUCATIONAL version.
    
    Goes beyond just naming the move - explains the IDEA.
    """
    try:
        move = board.parse_san(response_san)
    except:
        return f"Unknown response."
    
    piece = board.piece_at(move.from_square)
    if not piece:
        return f"Unknown response."
    
    sim = board.copy()
    is_capture = board.is_capture(move)
    sim.push(move)
    
    get_piece_name(piece)
    to_sq = move.to_square
    to_file = chess.square_file(to_sq)
    to_rank = chess.square_rank(to_sq)
    
    # ─── PAWN MOVES - Often the most instructive ───
    if piece.piece_type == chess.PAWN:
        # Pawn break - check if this pawn attacks enemy pawns/pieces
        attacked_by_pawn = list(sim.attacks(to_sq))
        enemy_pieces_attacked = [sq for sq in attacked_by_pawn 
                                  if sim.piece_at(sq) and sim.piece_at(sq).color != user_is_white]
        
        # Central pawn break (d5, e5, d4, e4 type moves)
        if to_sq in [chess.D5, chess.E5, chess.D4, chess.E4, chess.E6, chess.D6]:
            chess.square_name(to_sq)
            # Check what it opens
            if sim.is_check():
                return f"{response_san} breaks through with check! The center is torn open."
            
            # Check if it attacks pieces
            for attacked_sq in attacked_by_pawn:
                attacked = sim.piece_at(attacked_sq)
                if attacked and attacked.color != user_is_white and attacked.piece_type != chess.PAWN:
                    return f"{response_san} breaks in the center, attacking their {get_piece_name(attacked)}! This blows open the position."
            
            return f"{response_san} is a powerful pawn break! It opens lines and creates threats. h6 weakened this possibility."
        
        # Attacking pawn — detect forks (2+ non-pawn pieces attacked
        # simultaneously). Source bug: fb_c45f3552e4d9 said "f6 attacks
        # their knight" when f6 actually forked bishop + knight.
        if enemy_pieces_attacked:
            non_pawn_targets = [
                sq for sq in enemy_pieces_attacked
                if sim.piece_at(sq) and sim.piece_at(sq).piece_type != chess.PAWN
            ]
            if len(non_pawn_targets) >= 2:
                names = sorted({
                    get_piece_name(sim.piece_at(sq)) for sq in non_pawn_targets
                })
                if len(names) >= 2:
                    return (
                        f"{response_san} forks the {names[0]} and {names[1]} — "
                        f"double attack, you win material."
                    )
                # Two pieces of the same type forked (e.g., two knights)
                return (
                    f"{response_san} forks two {names[0]}s — "
                    f"double attack, you win material."
                )
            attacked = sim.piece_at(enemy_pieces_attacked[0])
            if attacked:
                return f"{response_san} attacks their {get_piece_name(attacked)}."
        
        # Passed pawn creation
        # Check if there are no enemy pawns in front
        is_passed = True
        for r in range(to_rank + 1, 8) if user_is_white else range(0, to_rank):
            for f in [to_file - 1, to_file, to_file + 1]:
                if 0 <= f <= 7:
                    sq = chess.square(f, r)
                    p = sim.piece_at(sq)
                    if p and p.piece_type == chess.PAWN and p.color != user_is_white:
                        is_passed = False
                        break
        
        if is_passed:
            return f"{response_san} creates a dangerous passed pawn!"
    
    # ─── CAPTURES ───
    if is_capture:
        captured = board.piece_at(to_sq)
        if captured:
            captured_name = get_piece_name(captured)
            attacker_value = _piece_value(piece)
            captured_value = _piece_value(captured)
            
            if captured_value > attacker_value:
                return f"{response_san} wins the {captured_name}! Free material."
            elif captured_value == attacker_value:
                # Check if recapture is problematic
                defenders = list(sim.attackers(not user_is_white, to_sq))
                if not defenders:
                    return f"{response_san} takes the {captured_name} for nothing — no recapture!"
                return f"{response_san} trades the {captured_name}."
            else:
                return f"{response_san} wins the {captured_name}."
    
    # ─── CHECKS ───
    if sim.is_check():
        # Analyze what kind of check
        # Is it a discovered check?
        if piece.piece_type not in [chess.QUEEN, chess.ROOK, chess.BISHOP]:
            # The checking piece might be different
            opp_king = sim.king(not user_is_white)
            checkers = list(sim.attackers(user_is_white, opp_king))
            for checker_sq in checkers:
                checker = sim.piece_at(checker_sq)
                if checker and checker_sq != to_sq:
                    return f"{response_san} unleashes a discovered check! Devastating."
        
        return f"{response_san} gives check, forcing their king to move."
    
    # ─── ATTACKS ON VALUABLE PIECES (with fork detection) ───
    # Collect every enemy non-pawn piece this move attacks. If 2+, name
    # the fork explicitly. If 1, fall back to the single-target template.
    enemy_targets = []
    for attacked_sq in sim.attacks(to_sq):
        attacked = sim.piece_at(attacked_sq)
        if attacked and attacked.color != user_is_white and attacked.piece_type != chess.PAWN:
            enemy_targets.append(attacked)
    if len(enemy_targets) >= 2:
        names = sorted({get_piece_name(p) for p in enemy_targets})
        if len(names) >= 2:
            return (
                f"{response_san} forks the {names[0]} and {names[1]} — "
                f"double attack, you win material."
            )
        return (
            f"{response_san} forks two {names[0]}s — "
            f"double attack, you win material."
        )
    if len(enemy_targets) == 1:
        attacked = enemy_targets[0]
        if attacked.piece_type == chess.QUEEN:
            return f"{response_san} attacks their Queen!"
        if attacked.piece_type == chess.ROOK:
            return f"{response_san} attacks their Rook."
    
    # ─── KNIGHT MOVES ───
    if piece.piece_type == chess.KNIGHT:
        if to_sq in [chess.D5, chess.E5, chess.D4, chess.E4]:
            return f"{response_san} plants the knight powerfully in the center — hard to kick out!"
        
        # Outpost?
        # Check if the square can be attacked by enemy pawns
        can_be_attacked = False
        for f in [to_file - 1, to_file + 1]:
            if 0 <= f <= 7:
                for r in range(8):
                    sq = chess.square(f, r)
                    p = board.piece_at(sq)
                    if p and p.piece_type == chess.PAWN and p.color != user_is_white:
                        # Could this pawn ever attack our square?
                        if (user_is_white and r < to_rank) or (not user_is_white and r > to_rank):
                            can_be_attacked = True
                            break
        
        if not can_be_attacked:
            return f"{response_san} lands on a strong safe square — no pawns can challenge it!"
    
    # ─── BISHOP MOVES ───
    if piece.piece_type == chess.BISHOP:
        # Long diagonal?
        diag_length = len(list(sim.attacks(to_sq)))
        if diag_length >= 7:
            return f"{response_san} activates the bishop on a long diagonal."
    
    # ─── ROOK MOVES ───
    if piece.piece_type == chess.ROOK:
        # Open file?
        pawns_on_file = sum(1 for r in range(8) 
                           if board.piece_at(chess.square(to_file, r)) 
                           and board.piece_at(chess.square(to_file, r)).piece_type == chess.PAWN)
        if pawns_on_file == 0:
            return f"{response_san} seizes the open file — Rooks love open files!"
        
        # Seventh rank?
        if (user_is_white and to_rank == 6) or (not user_is_white and to_rank == 1):
            return f"{response_san} invades the seventh rank — threatens their pawns and cramps their king!"
    
    # ─── QUEEN MOVES ───
    if piece.piece_type == chess.QUEEN:
        # Check what it attacks
        attacked = list(sim.attacks(to_sq))
        valuable_targets = [sq for sq in attacked 
                           if sim.piece_at(sq) and sim.piece_at(sq).color != user_is_white 
                           and sim.piece_at(sq).piece_type in [chess.ROOK, chess.KNIGHT, chess.BISHOP]]
        if len(valuable_targets) >= 2:
            return f"{response_san} creates multiple threats — their position is crumbling!"
    
    # ─── LANDING ON WEAK SQUARES ───
    to_sq_name = chess.square_name(to_sq)
    if to_sq_name in weak_squares:
        return f"{response_san} exploits the weak {to_sq_name} square that they created."
    
    # ─── FALLBACK ───
    return f"{response_san} improves your position."


def _explain_opponent_move_with_context(
    board: chess.Board,
    move: chess.Move,
    user_color: str,
    pv_after: List[str],
    move_history_san: Optional[List[str]] = None,
    full_move_number: Optional[int] = None,
) -> Tuple[str, str]:
    """
    Explain opponent's move.

    First-pass: if the move is in known opening theory, prefer theory
    over invented "fun" copy. e5 in response to e4 should say
    "Open Game / King's Pawn Opening — symmetric center control. Leads
    to tactical play.", not "Pawn advances. They want the center! Don't
    let them have all the space. Push back!".

    Falls through to the legacy fun-text branches when theory has
    nothing to say.
    """
    move_san = board.san(move)
    piece = board.piece_at(move.from_square)

    sim = board.copy()
    sim.push(move)

    # ── Opening-theory first-pass ──
    # When move_history is available and we're in the opening phase,
    # use the opening detector to emit theory-grounded captions instead
    # of hardcoded "fun" text. Source bugs: fb_d0454a4088f3 / fb_e093213e873f
    # / fb_a12c4f9d39ed (opening moves got "Pawn advances to e5. They
    # want the center! Don't let them have all the space. Push back!"
    # instead of "King's Pawn Opening — Open game, both sides fight for
    # the center.").
    #
    # Try get_opening_theory_note first (curriculum-grade content for
    # named lines like the Queen's Gambit, Sicilian variations, etc.).
    # Fall back to detect_opening_from_moves (broader coverage including
    # bare e4/d4/c4/Nf3 + first responses) when curriculum has no entry.
    if move_history_san and full_move_number and full_move_number <= 12:
        try:
            from services.opening_theory_note import get_opening_theory_note
            note = get_opening_theory_note(
                move_history=move_history_san,
                move_number=full_move_number,
            )
            if note:
                opening_name = note.get("opening_name") or ""
                summary = (note.get("summary") or "").strip()
                key_rule = (note.get("key_rule") or "").strip()
                if opening_name and summary:
                    return (
                        f"{opening_name}: {summary}",
                        key_rule or f"Stay with the {opening_name.lower()} plan.",
                    )
        except Exception as exc:
            logger.debug(f"opening_theory_note failed (non-fatal): {exc}")

        # Detector fallback — covers the common "no curriculum entry"
        # case (e4-e5, d4-d5, e4-c5, etc.). Returns name + description
        # + introduction which are enough to teach with.
        try:
            from services.opening_mastery import detect_opening_from_moves
            info = detect_opening_from_moves(move_history_san)
            if info:
                opening_name = info.get("opening_name") or ""
                description = (info.get("description") or "").strip()
                introduction = (info.get("introduction") or "").strip()
                if opening_name and description:
                    # Description sometimes has " / " separating white
                    # vs black ideas — take the first half (more
                    # universally framed) for the narrative.
                    desc_short = description.split(" / ")[0].strip().rstrip(".")
                    return (
                        f"{opening_name} — {desc_short}.",
                        introduction.rstrip("!") + ("!" if introduction.endswith("!") else ".") if introduction else f"Stay with the {opening_name.lower()} plan.",
                    )
        except Exception as exc:
            logger.debug(f"detect_opening_from_moves failed (non-fatal): {exc}")

    # Check what this move threatens
    threats = []

    # 1. Does it create a direct threat?
    for sq, p in sim.piece_map().items():
        if p.color == (user_color == "white"):  # User's pieces
            attackers = sim.attackers(not (user_color == "white"), sq)
            defenders = sim.attackers(user_color == "white", sq)
            if len(attackers) > len(defenders):
                piece_name = _get_fun_piece_name(p)
                threats.append(f"eyeing your {piece_name} on {chess.square_name(sq)}")
    
    # 2. Is this a capture?
    if board.is_capture(move):
        captured = board.piece_at(move.to_square)
        if captured:
            captured_name = _get_fun_piece_name(captured)
            return (
                f"Chomp! They took your {captured_name}.",
                "Recapture? Check if it's worth it first!"
            )
    
    # 3. Is this castling?
    if board.is_castling(move):
        return (
            "They castled! Their King is tucked away safely now.",
            "Time to make a plan. Where's their weakness?"
        )
    
    # 4. Check for piece-specific ideas with FUN names
    if piece:
        if piece.piece_type == chess.PAWN:
            to_file = chess.square_file(move.to_square)
            if to_file in [3, 4]:  # d or e file
                return (
                    f"Pawn advances to {move_san}. They want the center!",
                    "Don't let them have all the space. Push back!"
                )
            return (
                f"Pawn to {move_san}. What's the plan behind it?",
                "Every pawn move creates a weakness. Where is it?"
            )
        
        elif piece.piece_type == chess.KNIGHT:
            to_sq = move.to_square
            if to_sq in [chess.C3, chess.F3, chess.C6, chess.F6]:
                return (
                    f"Their horsey hops to {move_san}. Classic development!",
                    "Keep developing. Don't fall behind!"
                )
            if to_sq in [chess.D5, chess.E5, chess.D4, chess.E4]:
                return (
                    f"Whoa! Their knight lands in the center with {move_san}. Strong!",
                    "Can you kick it out? Challenge that knight!"
                )
            return (
                f"Knight to {move_san}. Where's it heading?",
                "Watch where that horsey wants to jump next!"
            )
        
        elif piece.piece_type == chess.BISHOP:
            return (
                f"Bishop slides to {move_san}. Bishops love open diagonals!",
                "Make sure your pieces aren't on that diagonal!"
            )
        
        elif piece.piece_type == chess.ROOK:
            to_file = chess.square_file(move.to_square)
            file_pawns = len([sq for sq in chess.SQUARES if chess.square_file(sq) == to_file and board.piece_at(sq) and board.piece_at(sq).piece_type == chess.PAWN])
            if file_pawns == 0:
                return (
                    f"Tower Power! Their rook hits the open file with {move_san}.",
                    "Open files are dangerous. Contest it or block it!"
                )
            return (
                f"Rook moves to {move_san}.",
                "Rooks want open files. Don't give them one!"
            )
        
        elif piece.piece_type == chess.QUEEN:
            return (
                f"Her Majesty enters with {move_san}. Respect the Queen!",
                "The Queen is powerful but attackable. Can you harass her?"
            )
    
    # 5. If there's a threat, warn about it
    if threats:
        return (
            f"Watch out! {move_san} is {threats[0]}.",
            "Deal with this threat first, then continue your plan."
        )
    
    # 6. Fallback - but still useful
    return (
        f"They played {move_san}.",
        "Keep developing! Castle if you haven't."
    )


def _get_fun_piece_name(piece: chess.Piece) -> str:
    """Get clear piece names."""
    names = {
        chess.PAWN: "pawn",
        chess.KNIGHT: "knight",
        chess.BISHOP: "bishop",
        chess.ROOK: "rook",
        chess.QUEEN: "queen",
        chess.KING: "king"
    }
    return names.get(piece.piece_type, "piece")


# ─── GOOD MOVE RECOGNITION ───────────────────────────────────────────

def recognize_good_move(
    board: chess.Board,
    move: chess.Move,
    best_move: Optional[str],
    cp_loss: int,
    phase: str,
    opening_data: dict,
    pv_after_best: List[str] = None,
    eval_before: float = None,
    eval_after: float = None
) -> Tuple[str, Optional[str], bool]:
    """
    Recognize when user plays a good move - use FUN, MEMORABLE language!
    Returns: (narrative, concept_applied, is_best_move)
    
    NOW HANDLES: Critical situations like mate threats!
    """
    move_san = board.san(move)
    is_best = best_move and move_san.lower().replace("+", "").replace("#", "") == best_move.lower().replace("+", "").replace("#", "")
    
    piece = board.piece_at(move.from_square)
    
    concept_applied = None
    narrative = ""
    
    # ─── CRITICAL: Handle mate situations FIRST ───
    # Mate detected when eval_after is very high (±9000+) indicating forced mate
    # Or when there's a big eval swing indicating critical position
    
    board_after = board.copy()
    board_after.push(move)
    
    # Check if WE just gave checkmate
    if board_after.is_checkmate():
        return f"Checkmate. {move_san} ends the game.", "checkmate_delivery", True

    # ── Checks (non-mating) ──
    # Don't let development templates fire on a check. "Bc4+. Bishop on
    # an active diagonal." is wrong on so many levels — the news is the
    # check, not the bishop's diagonal. Route to a check-specific
    # template that names what the check forks/attacks if anything.
    if board_after.is_check():
        opp_color = not board_after.turn  # we just moved → opp's turn
        # What else does the moving piece attack besides the king?
        extras = []
        if move.to_square is not None:
            for sq in board_after.attacks(move.to_square):
                p = board_after.piece_at(sq)
                if (p and p.color == board_after.turn  # opp pieces (current turn = opp)
                        and p.piece_type != chess.KING
                        and p.piece_type != chess.PAWN):
                    extras.append(get_piece_name(p))
        if extras:
            # Check + extra attack = mini fork
            extra = extras[0]
            return (
                f"{move_san} — check, and attacks the {extra} too.",
                "double_attack_check",
                is_best,
            )
        return (
            f"{move_san} — check. Their king has to move or block.",
            "check_given",
            is_best,
        )

    # Check for mate threats (eval indicates forced mate - values near ±10000)
    if eval_after is not None:
        # We're getting mated (eval around -9000 to -10000 for mate scores)
        if eval_after <= -5000:  # Forced mate against us
            if is_best:
                return f"{move_san} — the only move. You're facing a forced mate; this puts up the best fight.", "defensive_critical", True
            else:
                return f"{move_san} delays it, but mate is coming. The position was already lost.", "defensive_critical", False

        # We're winning with mate (eval around +9000 to +10000)
        if eval_after >= 5000:
            if is_best:
                return f"{move_san} keeps the winning attack going. Mate is close.", "winning_attack", True
            else:
                return f"{move_san}. You're winning — keep playing accurate moves to close it out.", "winning_attack", False

        # Check if eval dropped significantly (position collapsed from okay to lost)
        if eval_before is not None:
            # Went from reasonable to getting mated
            if eval_before > -1000 and eval_after <= -5000:
                if is_best:
                    return f"{move_san} — the best option in a lost position. The damage was done earlier.", "best_in_lost", True
                else:
                    return f"{move_san} — but the position collapsed. This was the critical moment.", "desperate_defense", False

            # Went from reasonable to significantly worse (but not mate)
            if eval_before > -200 and eval_after <= -500:
                if is_best:
                    return f"{move_san} — best in a difficult position. You're under pressure.", "best_under_pressure", True
                else:
                    return f"{move_san} — things are tough here. Time to slow down.", "under_pressure", False

    # ─── Check if this matches opening theory ───
    typical_ideas = opening_data.get("typical_ideas", {})
    if move_san in typical_ideas:
        concept_applied = f"opening_{move_san.lower()}"
        narrative = f"{move_san}. {typical_ideas[move_san]}"
        return narrative, concept_applied, is_best

    # Castling
    if board.is_castling(move):
        concept_applied = "king_safety_castling"
        move_num = len(list(board.move_stack)) // 2 + 1
        if move_num <= 10:
            narrative = "Castled. King's in the corner, rook becomes active."
        else:
            narrative = "Castled. Should have come sooner — but the king is safe now."
        return narrative, concept_applied, is_best

    # Development by piece type
    if piece:
        back_rank = 0 if piece.color == chess.WHITE else 7

        if piece.piece_type == chess.KNIGHT:
            to_sq = move.to_square
            if to_sq in [chess.F3, chess.C3, chess.F6, chess.C6]:
                concept_applied = "knight_development"
                narrative = f"{move_san}. Knights are strongest on f3/c3 — they control the center from here."
                if is_best:
                    narrative = f"{move_san}. The right square for the knight here."
                return narrative, concept_applied, is_best
            elif to_sq in [chess.E5, chess.D5, chess.E4, chess.D4]:
                concept_applied = "central_knight"
                narrative = f"{move_san}. Knight in the center, hard to kick out."
                return narrative, concept_applied, is_best

        elif piece.piece_type == chess.BISHOP:
            if chess.square_rank(move.from_square) == back_rank:
                concept_applied = "bishop_development"
                to_sq = move.to_square
                to_file = chess.square_file(to_sq)
                if to_file in [1, 2, 5, 6]:  # b, c, f, g files - active squares
                    narrative = f"{move_san}. Bishop on an active diagonal."
                else:
                    narrative = f"{move_san}. Bishop out — open diagonal ahead."
                return narrative, concept_applied, is_best

        elif piece.piece_type == chess.PAWN:
            to_file = chess.square_file(move.to_square)
            if to_file in [3, 4]:  # d or e file
                to_rank = chess.square_rank(move.to_square)
                if (piece.color == chess.WHITE and to_rank == 3) or (piece.color == chess.BLACK and to_rank == 4):
                    concept_applied = "center_control"
                    narrative = f"{move_san}. Takes space in the center."
                    return narrative, concept_applied, is_best

        elif piece.piece_type == chess.ROOK:
            to_file = chess.square_file(move.to_square)
            file_pawns = len([sq for sq in chess.SQUARES if chess.square_file(sq) == to_file and board.piece_at(sq) and board.piece_at(sq).piece_type == chess.PAWN])
            if file_pawns == 0:
                concept_applied = "rook_on_open_file"
                narrative = f"{move_san}. Rook on an open file — controls the whole column."
                return narrative, concept_applied, is_best

    # Capture that wins material
    if board.is_capture(move):
        captured = board.piece_at(move.to_square)
        if captured:
            attacker_value = _piece_value(piece)
            captured_value = _piece_value(captured)
            if captured_value > attacker_value:
                concept_applied = "winning_material"
                narrative = f"{move_san} wins material — straight gain."
                return narrative, concept_applied, is_best

    # Generic best move
    if is_best:
        sim = board.copy()
        sim.push(move)

        for sq, p in sim.piece_map().items():
            if p.color != piece.color:
                attackers = sim.attackers(piece.color, sq)
                if attackers:
                    narrative = f"{move_san}. Creates a new threat — they have to respond."
                    return narrative, "found_best_move", True

        narrative = f"{move_san}. Best move here."
        return narrative, "found_best_move", True

    if cp_loss < 10:
        return f"{move_san}. Solid.", None, False

    return f"{move_san}.", None, False


def _piece_value(piece: chess.Piece) -> int:
    """Get approximate piece value."""
    values = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 0}
    return values.get(piece.piece_type, 0)


# ─── NARRATIVE GENERATION ────────────────────────────────────────────

def generate_simple_narrative(
    plan: ChessPlan,
    move_san: str,
    best_move: Optional[str],
    cp_loss: int,
    already_acknowledged: bool
) -> str:
    """
    Generate a simple, 1200-friendly narrative.
    
    If user already acknowledged this concept, keep it brief.
    If not, include the learning.
    """
    if already_acknowledged:
        # Brief reminder
        if plan.concept_type == "opening":
            return f"{move_san} — you know this position. {best_move} was better."
        return f"{move_san} loses something. You've seen this pattern before."
    
    # Full explanation for new concepts
    parts = []
    
    # Start with what they tried to do (acknowledge intent)
    parts.append(f"You played {move_san}.")
    
    # The problem (simple)
    if plan.current_problem:
        parts.append(plan.current_problem)
    
    # The consequence (show the future)
    if plan.consequence:
        parts.append(plan.consequence)
    
    # The better approach
    if plan.better_approach:
        parts.append(plan.better_approach)
    
    return " ".join(parts)


# ─── MAIN ORCHESTRATOR ───────────────────────────────────────────────

async def _get_adaptive_config(db, user_id: str) -> Dict:
    """
    Get adaptive decryption config based on player rating + known weaknesses.
    
    Philosophy:
    - 1100 player: Only blunders/mistakes. Inaccuracies are noise.
    - 1400 player: Blunders/mistakes + inaccuracies that match known weaknesses.
    - 1700+ player: Everything.
    - If a known weakness reappears: ALWAYS explain, even at low cp_loss.
    """
    config = {
        "rating": 1200,
        "min_cp_explain": 100,   # Only explain moves with cp_loss >= this
        "min_cp_detail": 200,    # Only show detailed plans for moves >= this
        "known_weaknesses": set(),  # concept_ids / pattern types to always explain
        "weakness_patterns": {},    # pattern_type -> count (for emphasis)
    }

    if db is None:
        return config

    try:
        # Get player rating from profile
        profile = await db.player_profiles.find_one(
            {"user_id": user_id},
            {"_id": 0, "estimated_elo": 1, "current_rating": 1}
        )
        if profile:
            config["rating"] = profile.get("estimated_elo") or profile.get("current_rating") or 1200

        # Get known weaknesses from player identity
        identity = await db.player_identities.find_one(
            {"user_id": user_id},
            {"_id": 0, "blunder_taxonomy": 1, "priority_focus": 1, "learning_velocity": 1}
        )
        if identity:
            taxonomy = identity.get("blunder_taxonomy", {})
            by_type = taxonomy.get("by_type", {})
            # Top 3 most frequent weakness patterns
            sorted_types = sorted(by_type.items(), key=lambda x: x[1], reverse=True)
            for ptype, count in sorted_types[:3]:
                config["known_weaknesses"].add(ptype)
                config["weakness_patterns"][ptype] = count

            priority = identity.get("priority_focus")
            if priority:
                config["known_weaknesses"].add(priority)

            # Also add worsening areas
            velocity = identity.get("learning_velocity", {})
            for area in velocity.get("worsening_areas", []):
                config["known_weaknesses"].add(area)

        # Adaptive thresholds based on rating
        rating = config["rating"]
        # The explain threshold is shared with the analysis worker's caption
        # writer (services.severity), so a move both grade the same way.
        from services.severity import min_cp_explain_for_rating
        config["min_cp_explain"] = min_cp_explain_for_rating(rating)
        if rating < 1200:
            config["min_cp_detail"] = 150
        elif rating < 1400:
            config["min_cp_detail"] = 120
        elif rating < 1600:
            config["min_cp_detail"] = 80
        else:
            config["min_cp_detail"] = 50

        logger.info(f"[ADAPTIVE] Rating={rating}, min_explain={config['min_cp_explain']}, weaknesses={config['known_weaknesses']}")

    except Exception as e:
        logger.warning(f"Could not load adaptive config: {e}")

    return config


def _get_move_priority(
    severity: str,
    cp_loss: int,
    plan: object,
    config: Dict,
    is_user: bool,
) -> str:
    """
    Determine decryption priority for a move.
    Returns: "essential" | "weakness_match" | "growth" | "silent"
    
    essential: Always show (blunders, mistakes, opponent blunders)
    weakness_match: Matches a known weakness — show with emphasis
    growth: Inaccuracy worth explaining at this level
    silent: Skip detailed explanation
    """
    if not is_user:
        # Opponent moves: show blunders/mistakes, skip the rest
        if severity in ("opp_blunder", "opp_mistake"):
            return "essential"
        return "context"

    if severity in ("blunder",):
        return "essential"
    if severity in ("mistake",):
        return "essential"

    # Check if this move matches a known weakness pattern
    if plan and hasattr(plan, 'concept_id') and plan.concept_id:
        concept = plan.concept_id.lower()
        for weakness in config.get("known_weaknesses", set()):
            if weakness.lower() in concept or concept in weakness.lower():
                return "weakness_match"

    # Inaccuracies: only explain if cp_loss meets the adaptive threshold
    if severity == "inaccuracy":
        if cp_loss >= config.get("min_cp_explain", 100):
            return "growth"
        return "silent"

    # Good moves
    return "silent"


def _concept_sentence_for_move(
    board_before, move_san, user_color, full_move_number, eval_data,
    verify_correction=None,
):
    """The one sentence a promoted concept detector may say about this move.

    Six detectors were unmuted on 2026-10-17 (docs/detectors_speak_scope.md)
    after board-verifier evidence: coached_development 286/286, opening_center
    222/222, concept_rook_open_file 202/202, concept_central_pawn_break
    177/177, endgame_king_centralization 80/80 inside its piece-count gate,
    opening_castling 61/61.

    A correction speaks only when `verify_correction` confirms it. Measured
    against a fresh depth-18 look the raw claim held 84-88%, so one in eight
    would name an improvement the engine does not back; the verifier is built
    once per review by `_verified_correction_lookup` and anything it cannot
    settle stays unsaid.
    """
    try:
        import chess as _chess
        from services.caption_concept_sentences import pick_concept_sentence
        from services.concept_detectors._runner import run_detectors_for_move

        move = board_before.parse_san(move_san)
        colour = _chess.WHITE if str(user_color).lower() == "white" else _chess.BLACK
        if board_before.turn != colour:
            return None
        outcomes = run_detectors_for_move(
            board_before,
            move,
            colour,
            move_number=full_move_number,
            best_move_san=(eval_data or {}).get("best_move"),
            best_move_uci=(eval_data or {}).get("best_move_uci"),
            cp_loss=(eval_data or {}).get("cp_loss"),
            mate_info=(eval_data or {}).get("mate_info"),
            include_shadow=True,
        )
        if not outcomes:
            return None
        return pick_concept_sentence(
            outcomes=outcomes,
            board_before=board_before,
            move=move,
            user_color=colour,
            verify_correction=verify_correction,
        )
    except Exception:
        # A detector must never be able to break a game review.
        return None


def _concept_idea_already_said(caption_rule, skill_id):
    """Has the caption above this sentence already made the same point?"""
    try:
        from services.caption_concept_sentences import already_said
        return already_said(caption_rule, skill_id)
    except Exception:
        return False


async def _verified_correction_lookup(pgn, user_color, move_evaluations):
    """Check, before the review is written, which corrections are true.

    A correction says a move the player did NOT play was better. The detectors
    decide that from the best move stored at analysis time, and measured
    against a fresh depth-18 look that claim held only 84-88% -- so one in
    eight would tell a player to develop a piece when the strongest move was a
    queen move developing nothing.

    This finds the candidates, hands them to an engine OFF the event loop, and
    returns a lookup the per-move loop can read without blocking. Bounded at
    MAX_CHECKS_PER_GAME, and anything it cannot settle stays unsaid.
    """
    try:
        import asyncio as _asyncio
        import io as _io

        import chess as _chess
        import chess.pgn as _chess_pgn

        from services.caption_concept_corrections import (
            verdict_lookup,
            verify_corrections,
        )
        from services.caption_concept_sentences import (
            CONCEPT_PREDICATES,
            WRONG,
            may_speak,
        )
        from services.concept_detectors._runner import run_detectors_for_move

        game = _chess_pgn.read_game(_io.StringIO(str(pgn or "")))
        if game is None:
            return None
        colour = _chess.WHITE if str(user_color).lower() == "white" else _chess.BLACK
        by_move = {}
        for row in (move_evaluations or []):
            by_move[(row.get("move_number"), row.get("move"))] = row

        candidates = []
        board = game.board()
        for move in game.mainline_moves():
            try:
                san = board.san(move)
            except Exception:
                break
            if board.turn == colour:
                row = by_move.get((board.fullmove_number, san)) or {}
                try:
                    outcomes = run_detectors_for_move(
                        board, move, colour,
                        move_number=board.fullmove_number,
                        best_move_san=row.get("best_move"),
                        best_move_uci=row.get("best_move_uci"),
                        cp_loss=row.get("cp_loss"),
                        mate_info=row.get("mate_info"),
                        include_shadow=True,
                    )
                except Exception:
                    outcomes = []
                for skill_id, outcome in outcomes:
                    predicate = CONCEPT_PREDICATES.get(skill_id)
                    if outcome == WRONG and predicate and may_speak(skill_id):
                        candidates.append((board.fen(), san, colour == _chess.WHITE, predicate))
                        break
            board.push(move)

        if not candidates:
            return None
        verdicts = await _asyncio.to_thread(verify_corrections, candidates)
        if not verdicts:
            return None
        logger.info(
            "[CONCEPT_CORRECTION] checked %d, %d hold",
            len(verdicts), sum(1 for v in verdicts.values() if v),
        )
        return verdict_lookup(verdicts)
    except Exception as exc:
        logger.info("[CONCEPT_CORRECTION] verification skipped: %s", exc)
        return None


async def generate_game_decryption_v5(
    pgn: str,
    user_color: str,
    move_evaluations: List[Dict],
    user_id: str,
    db,  # MongoDB database reference
    game_id: Optional[str] = None,
    opponent_move_evaluations: Optional[List[Dict]] = None,
    game_teaching_plan_output: Optional[Dict[str, object]] = None,
    persist_learning_side_effects: bool = True,
    allow_llm_polish: bool = True,
    candidate_evidence_builder: Optional[
        Callable[[Mapping[str, Any]], tuple[Any, Mapping[str, Any]]]
    ] = None,
) -> List[Dict]:
    """
    Generate V5 "Thinking Simulator" coaching for a game.
    
    Key differences from V4:
    1. Coaches EVERY move (not just mistakes)
    2. Extracts PLANS (not just moves)
    3. Tracks concept acknowledgment
    4. Simple, 1200-friendly language

    NOTE on game_id: this param is optional in the signature (legacy:
    audit/probe scripts call without it) but if it's None the per-move
    `authored_caption_overrides` lookup is silently SKIPPED — overrides
    never reach the stored caption. Production callers (coach.py route,
    analysis_worker.py initial-analysis path) MUST pass it. A regression
    on this exact gap was caught 2026-06-06 (fb_4899b11157fa).
    """
    if game_id is None:
        # Loud warning so any future caller forgetting game_id surfaces
        # in logs immediately. Authored overrides will be skipped.
        logger.warning(
            "[v5_decryption] game_id=None — authored_caption_overrides "
            "lookup will be silently skipped for every move in this game. "
            "Production callers should pass game_id; only audit/probe "
            "scripts should accept the override-skip."
        )
    try:
        # Parse game
        game = chess.pgn.read_game(io.StringIO(pgn))
        if not game:
            logger.error("Could not parse PGN")
            return []
        
        moves = list(game.mainline_moves())
        _pgn_time_control = str(game.headers.get("TimeControl") or "")
        _pgn_result = str(game.headers.get("Result") or "")
        try:
            _white_header_rating = int(game.headers.get("WhiteElo") or 0) or None
        except (TypeError, ValueError):
            _white_header_rating = None
        try:
            _black_header_rating = int(game.headers.get("BlackElo") or 0) or None
        except (TypeError, ValueError):
            _black_header_rating = None
        _v5_opponent_rating = (
            _black_header_rating if user_color == "white" else _white_header_rating
        )
        # Resolve the game owner's rating ONCE per render (Q1, 2026-07-14).
        # The pipeline's rating-band caption gate (suppress sub-threshold
        # "is a mistake" critiques for lower-rated players) only fires when
        # MoveInputs.user_rating is set — and this path never set it, so an
        # 800 and an 1800 got identical framing on every review. Canonical
        # accessor per single-source rule: rating_resolver.get_current_rating.
        _v5_user_rating = None
        _u_doc = None
        try:
            from services.rating_resolver import get_coaching_rating
            _u_doc = await db.users.find_one({"user_id": user_id}) if user_id else None
            _p_doc = await db.player_profiles.find_one({"user_id": user_id}) if user_id else None
            if _u_doc or _p_doc:
                _v5_user_rating = await get_coaching_rating(
                    db,
                    user_id,
                    user=_u_doc or {},
                    profile=_p_doc or {},
                )
                logger.info(f"[DECRYPTION V5] user_rating resolved: {_v5_user_rating}")
        except Exception as _rr_exc:
            logger.info(f"[DECRYPTION V5] rating resolve failed (band gate stays off): {_rr_exc}")

        _exact_endgame_visible_for_user = False
        _human_policy_for_user = False
        try:
            from services.game_review_contracts import (
                personalized_game_review_access,
                personalized_review_quality_v2_enabled,
            )
            _exact_endgame_visible_for_user = bool(
                _u_doc
                and personalized_game_review_access(_u_doc).enabled
                and personalized_review_quality_v2_enabled()
                and _exact_endgame_review_enabled is not None
                and _exact_endgame_review_enabled()
            )
            _human_policy_for_user = bool(
                _u_doc
                and personalized_game_review_access(_u_doc).enabled
                and _human_policy_evidence_enabled is not None
                and _human_policy_evidence_enabled()
            )
        except Exception as _exact_access_exc:
            logger.info(
                f"[exact_endgame] access resolution failed; staying silent: {_exact_access_exc}"
            )

        # Detect opening
        opening_name, eco_code = detect_opening_from_pgn(pgn)
        opening_data = get_opening_data(eco_code, opening_name)
        logger.info(f"[DECRYPTION V5] Opening: {opening_name or 'Unknown'} ({eco_code or 'N/A'})")

        # v69 (2026-05-22): scan the PGN for traps so we can surface the
        # trap NAME in captions when the user missed a punishment
        # (role="setter" in scanner terminology — user is the punisher
        # who failed to land the trap_line). Mohit caught the gap on
        # game fc97ee1d (Damiano Defense missed by white on m3, still
        # the engine's plan on m7).
        try:
            from services.trap_scanner import scan_pgn_for_traps
            game_trap_fires = scan_pgn_for_traps(pgn, user_color)
        except Exception as _trap_scan_exc:
            logger.info(f"[trap_scan] failed: {_trap_scan_exc}")
            game_trap_fires = []
        
        # Corrections are checked once, up front, off the event loop. The
        # per-move loop then only reads the answer.
        _correction_verifier = await _verified_correction_lookup(
            pgn, user_color, move_evaluations
        )

        # Build eval lookup by FEN
        from services.mate_state import with_whites_eval_after
        eval_lookup = {}
        for eval_data in move_evaluations:
            fen = eval_data.get("fen_before", "")
            if fen:
                fen_key = " ".join(fen.split()[:4])
                # A mate score is put on White's side once, here, so that no
                # reader below can flip a Black player's own mate into a loss.
                eval_lookup[fen_key] = with_whites_eval_after(eval_data, user_color)

        # 2026-06-06 — merge opponent mistake/blunder analysis into the
        # lookup so opp moves carry best_move + PV (previously discarded;
        # see stockfish_service Phase 0). Keyed by FEN, opp-to-move
        # positions have different fens than user-to-move positions so
        # there's no collision with the user entries above. Fallback:
        # if not passed in, query the stored analysis by game_id (covers
        # the regen path where the data is already persisted).
        _opp_evals = opponent_move_evaluations
        if _opp_evals is None and game_id:
            try:
                _ga = await db.game_analyses.find_one(
                    {"game_id": game_id},
                    {"_id": 0, "stockfish_analysis.opponent_move_evaluations": 1},
                )
                _opp_evals = (
                    (_ga or {}).get("stockfish_analysis", {})
                    .get("opponent_move_evaluations") or []
                )
            except Exception as _opp_err:
                logger.info(f"[v5] opp eval lookup fetch failed (non-fatal): {_opp_err}")
                _opp_evals = []
        for _oe in (_opp_evals or []):
            _ofen = _oe.get("fen_before", "")
            if _ofen:
                _okey = " ".join(_ofen.split()[:4])
                # Don't clobber a user entry if one somehow shares the key.
                eval_lookup.setdefault(_okey, _oe)

        # Phase 3 personalized review planner. The optional mutable output is
        # supplied only by production persistence callers. Observation facts
        # are regenerated through the existing canonical deriver because the
        # initial-analysis worker stores them after V5 runs. No engine, LLM or
        # database write is added here. This shadow work is deliberately
        # independent of the player-facing feature flag: persistence callers
        # collect it while the public V5 response remains byte-compatible.
        _review_shadow_observations: Dict[int, Dict] = {}
        _review_shadow_events = []
        _review_shadow_features = {}
        _review_hidden_opportunity_evaluations = []
        _review_hidden_consumed_row_ids = set()
        _review_hidden_rows_by_fen = {}
        _candidate_context_by_event_id: Dict[str, Dict[str, Any]] = {}
        _review_shadow_ready = False
        if game_teaching_plan_output is not None and game_id:
            for _review_row in [
                *list(move_evaluations or []),
                *list(_opp_evals or []),
            ]:
                _review_row_fen = str(_review_row.get("fen_before") or "")
                if not _review_row_fen:
                    continue
                _review_row_key = " ".join(_review_row_fen.split()[:4])
                _review_hidden_rows_by_fen.setdefault(
                    _review_row_key, []
                ).append(_review_row)
            try:
                from services.game_review_shadow_runtime import derive_current_review_observations
                _review_shadow_observations = derive_current_review_observations(
                    game_id=game_id,
                    user_id=user_id,
                    user_color=user_color,
                    pgn=pgn,
                    move_evaluations=move_evaluations,
                    opponent_move_evaluations=_opp_evals or [],
                )
                _review_shadow_ready = True
            except Exception as _review_obs_exc:
                logger.warning(
                    "[personalized-review-shadow] observation derivation failed "
                    f"for {game_id}: {_review_obs_exc}"
                )
        
        # The one move the game turned on, named the same on every page.
        from services.student_evidence import turning_move
        _turning = turning_move(move_evaluations, user_color, _pgn_result) or {}

        # Get user's acknowledged concepts
        acknowledged_concepts = set()
        if db is not None:
            try:
                cursor = db.user_concept_understanding.find(
                    {"user_id": user_id, "acknowledged": True},
                    {"concept_id": 1}
                )
                async for doc in cursor:
                    acknowledged_concepts.add(doc.get("concept_id"))
            except Exception as e:
                logger.warning(f"Could not fetch acknowledged concepts: {e}")
        
        # Get adaptive config (rating-based filtering + known weaknesses)
        adaptive = await _get_adaptive_config(db, user_id)

        # Stage 4 — load the same evidence-backed player context used by
        # Play with Coach, once per game rather than once per move.  Review
        # passes it in shadow-only mode until the causal-personal renderer is
        # explicitly enabled, so this creates measurement without changing
        # current visible captions.
        _v5_player_caption_context: Dict = {}
        try:
            from services.coach_conductor import load_player_caption_context
            _v5_player_caption_context = await load_player_caption_context(db, user_id)
        except Exception as _pc_exc:
            logger.info(f"[stage4] player caption context unavailable: {_pc_exc}")
            _v5_player_caption_context = {}
        
        # Process each move, from the position the PGN says the game began
        # in. This was `chess.Board()`, the standard start, so a game with a
        # FEN tag (lichess "From Position" thematic arenas, Chess960) diverged
        # at ply 0: no card's fen_before matched an engine row, every card
        # came out good / 0 cp / silent with no caption and no why button, and
        # the SANs were taken on the wrong board ("hxh4", "Qxc2"). Mohit
        # 2026-11-05 on 10c92688, a Benoni arena game the engine faulted on 7
        # of his 12 moves: "why no caption and analysis here?". Found 11-02
        # (46 games, 11 users), applied now. The engine side already replays
        # from game.board() (stockfish_service.py:808), as does the hidden-
        # opportunity pass above.
        decryption_data = []
        from services.tactic_caption import just_taken_by
        board = game.board()
        prev_move = None
        prev_capture = None  # the square the move before took on, if it took something
        prev_taken = None    # (that square, the piece it took)
        # v72 (2026-05-23) — P2 detector memory. Buffer pattern-miss
        # events as user mistakes get captioned; flush in bulk to the
        # user_pattern_events collection at the end of the game so the
        # whole batch is one DB call. Build-events function is pure;
        # the DB write is gated on db != None AND a non-empty user_id.
        pattern_miss_events: List[Dict] = []
        prev_user_eval_after = None  # Track eval after user's last move

        # ── P3 cross-move missed-opportunity tracker (the moat) ───────
        # Game-wide: the standing opportunity the user keeps passing up
        # (a principle-bearing engine best move declined on consecutive
        # user moves). When it recurs -> "again / still"; when finally
        # played -> "you finally took it". Claude can't do this per-move.
        # {"best_san": str, "principle": str, "count": int} | None
        _missed_opp = None

        # Published coach studies (why queue), by position: a card for one of
        # these positions shows the study as its caption, labelled as the
        # coach's (docs/why_study_on_card_scope.md, 2026-11-12). One small read.
        try:
            from services.why_queue import published_studies_by_key as _published_studies_by_key
            _published_studies = await _published_studies_by_key(db)
        except Exception:
            _published_studies = {}

        # ── Teaching-layer suppression state ──────────────────────────
        # Catalog declares per-principle suppression semantics:
        #   once_per_move        — default; no game-state filter
        #   once_per_state_entry — fire on transitions from "not firing
        #                          last move" to "firing this move"
        #   once_per_game        — fire only the FIRST time per game
        # Detectors are pure (no game-state); filtering happens here.
        # Without this, state-persistent principles like END_KING_ACTIVE
        # spammed 34k times across the audit corpus (first audit pass
        # surfaced the gap).
        principles_fired_this_game: set = set()
        principles_fired_last_move: set = set()
        # State-keyed suppression set (Phase 0.5, 2026-05-18):
        # tracks (principle_id, state_key) tuples so the same principle
        # CAN fire again when board state meaningfully changes (different
        # focal squares, different king pair, different best-move family).
        # See project_suppression_key_overhaul.md for the design.
        state_keys_fired_this_game: set = set()
        conductor_threads_pulled_this_game: set = set()
        # TIER 3 shape-pattern suppression — same convention as principles:
        # each pattern fires at most once per game, so the cue stays a
        # memorable marker instead of a repeated label.
        shapes_fired_this_game: set = set()
        # v78 (2026-05-23) — board_state_describer suppression. Same
        # bs_* fact firing on consecutive moves is spammy ("rook on f8
        # has only 1 legal move" on m11, m12, m17, m18 in a row).
        # Window=1 (default in central layer's
        # inject_board_state_describer_clause) suppresses immediately-
        # consecutive repeats. The list is owned by V5 (per-game) and
        # passed to the central call each move; the helper appends new
        # fact_ids and trims to bs_window_size.
        _bs_recent_window: List[set] = []

        # Trap + opening recognition state (walked statefully across the game).
        # `played_san_so_far` accumulates SAN of every move played; trap and
        # opening lookup compare against this sequence each move.
        played_san_so_far: List[str] = []
        active_trap: Optional[Dict[str, Any]] = None
        active_trap_setup_completed_by_user: Optional[bool] = None
        active_trap_step_cursor: int = 0

        _prev_user_line = None
        # Every move of the game in SAN, so a card can say what the game did
        # after a trap's bait was taken (MoveInputs.game_san_after).
        _game_sans: List[str] = []
        try:
            _sans_board = game.board()
            for _mv in moves:
                _game_sans.append(_sans_board.san(_mv))
                _sans_board.push(_mv)
        except Exception:
            _game_sans = []
        for idx, move in enumerate(moves):
            # Defensive: a small share of corpus games have PGN ↔
            # move_evaluations drift where the next mainline move
            # isn't legal in the replayed board state. Skip the
            # offending move rather than aborting the entire game.
            try:
                move_san = board.san(move)
            except (AssertionError, ValueError, chess.IllegalMoveError) as _drift_exc:
                logger.warning(
                    f"[V5] PGN-replay drift at idx={idx} ({move.uci()}): "
                    f"{_drift_exc}. Skipping this move; remainder of game "
                    f"continues."
                )
                continue
            full_move_number = (idx // 2) + 1
            # Whose move it is comes from the board, as it does on the engine
            # side (stockfish_service.py:820): a game that begins from a FEN
            # with Black to move would otherwise have every side flipped.
            is_white = (board.turn == chess.WHITE)
            is_user = (user_color == "white" and is_white) or (user_color == "black" and not is_white)
            _decision = None
            _inputs = None
            _review_event_contract = None
            _review_prompt_contract = None

            # v70 (2026-05-23): "Play this line" support. Initialize the
            # per-iteration coach-line state here so it's defined even
            # when no detector populates it; the move_output assembly
            # below reads these unconditionally.
            _trap_steps_for_iter: Optional[List[Dict]] = None
            _coach_line_length_hint_for_iter: Optional[int] = None
            # v78.4 (2026-05-24) — Mohit: "Play this line" should also
            # fire on opp mistakes/blunders. For opp moves we can't
            # rely on pv_after_best (empty for opp positions) so we
            # build the line explicitly: [opp's played move, user's
            # best reply, opp's followup, user's continuation]. That
            # tells the full coaching story — "watch what they did,
            # then watch how you should have punished it."
            _coach_line_moves_for_iter: Optional[List[str]] = None

            # Get eval data - for user moves, from current position; for opponent, we'll use next position
            fen_key = " ".join(board.fen().split()[:4])
            eval_data = eval_lookup.get(fen_key, {})
            cp_loss = abs(eval_data.get("cp_loss", 0)) if is_user else 0

            # Mate-sentinel cp_loss capture — when the engine returns a
            # mate-loss as eval_after, cp_loss may be absent/0 in the
            # stored eval_data even though the move walked into mate.
            # Recompute cp_loss from eval_before + eval_after when those
            # are available and the stored cp_loss looks suspicious.
            # Source bug: fb_a9ac9f02affa (Rxc3 = "Equal trade" caught by
            # Phase 2 audit at +381cp swing; underlying severity was tagged
            # "good" because the stored cp_loss didn't reflect the swing).
            # A loss measured by scoring the played and the best move in ONE
            # search (stockfish_service.played_vs_best) is the engine's answer;
            # the swing between two separate searches below only adds their
            # noise, so it does not get to raise it.
            _same_root_loss = eval_data.get("cp_loss_basis") == "same_root"
            if is_user and not _same_root_loss:
                eval_before_v = eval_data.get("eval_before")
                eval_after_v = eval_data.get("eval_after")
                if eval_before_v is not None and eval_after_v is not None:
                    user_eval_before = eval_before_v if user_color == "white" else -eval_before_v
                    user_eval_after = eval_after_v if user_color == "white" else -eval_after_v
                    derived_loss = max(0, user_eval_before - user_eval_after)
                    cp_loss = max(cp_loss, derived_loss)
            
            # For opponent moves, calculate eval swing using:
            # - eval BEFORE opponent move = eval AFTER user's last move (prev_user_eval_after)
            # - eval AFTER opponent move = eval BEFORE user's next move (look ahead)
            opp_eval_before = None
            opp_eval_after = None
            opp_cp_loss = 0
            if not is_user:
                opp_eval_before = prev_user_eval_after
                # Look ahead to get eval after opponent's move
                if idx + 1 < len(moves):
                    # Simulate opponent's move to get the FEN that will be user's turn
                    sim_board = board.copy()
                    sim_board.push(move)
                    next_fen_key = " ".join(sim_board.fen().split()[:4])
                    next_eval_data = eval_lookup.get(next_fen_key, {})
                    opp_eval_after = next_eval_data.get("eval_before")  # This is the eval at user's next turn
                
                # Calculate opponent's cp_loss (from opponent's perspective, positive = bad for them)
                if opp_eval_before is not None and opp_eval_after is not None:
                    if user_color == "white":
                        # User is white, opponent is black
                        # If eval went from -100 to +50, opponent blundered (swing of 150 in user's favor)
                        opp_cp_loss = opp_eval_after - opp_eval_before
                    else:
                        # User is black, opponent is white
                        # If eval went from +100 to -50, opponent blundered (swing of 150 in user's favor)
                        opp_cp_loss = opp_eval_before - opp_eval_after
                elif eval_data.get("cp_loss"):
                    # No evaluation of ours on one side of it (the game's last
                    # move, or a gap). Unread, the zero praised a losing move.
                    opp_cp_loss = abs(eval_data["cp_loss"])
                # The swing above is the user's eval after their move minus
                # the eval at their next turn: two separate searches, so a
                # move Stockfish itself plays could read 30-60 points "worse"
                # (galsanje 23...Nxf1, best move, shipped as "a small
                # mistake"). When the opponent's own row scored the played and
                # the best move in one search, that is the grade.
                if _same_root_loss and eval_data.get("cp_loss") is not None:
                    opp_cp_loss = max(0, int(eval_data["cp_loss"]))

            phase = detect_phase(board, full_move_number)
            
            # v100 step 2/12 (2026-05-26): severity classification +
            # practical-severity + forced-recapture extracted to
            # services/caption_pipeline.compute_severity_for_move. Same
            # logic — V5 service is now thin caller. PWC will use the
            # same helper once live_v5_teaching is wired (step 9).
            # Book-move and best-equals-played sanity downgrades stay
            # INLINE below for this extraction (they're not yet safe to
            # auto-apply in PWC where book-move detection has different
            # implications). They'll fold into the helper in a future
            # commit once PWC consumes the pipeline end-to-end.
            _user_post_eval_for_severity = None
            _ea = eval_data.get("eval_after")
            if _ea is not None:
                _user_post_eval_for_severity = (
                    _ea if user_color == "white" else -_ea
                )
            # The same eval one move earlier. Without it the mate hatch
            # cannot tell a move that walked into a mate from one played
            # while already being mated, and forces "blunder" on both.
            _user_pre_eval_for_severity = None
            _eb_sev = eval_data.get("eval_before")
            if _eb_sev is not None:
                _user_pre_eval_for_severity = (
                    _eb_sev if user_color == "white" else -_eb_sev
                )
            _sev = _compute_severity_for_move(
                cp_loss=cp_loss,
                opp_cp_loss=opp_cp_loss,
                is_user=bool(is_user),
                is_white=bool(is_white),
                user_color=user_color,
                mate_sentinel_eval_cp=_user_post_eval_for_severity,
                mate_sentinel_eval_before_cp=_user_pre_eval_for_severity,
                # White-POV evals for practical-severity (the function
                # does its own sign-flip based on mover_is_white).
                user_eval_before_white_pov=eval_data.get("eval_before"),
                user_eval_after_white_pov=eval_data.get("eval_after"),
                opp_eval_before=opp_eval_before,
                opp_eval_after=opp_eval_after,
                board_before=board,
                played_move=move,
                full_move_number=full_move_number,
                prev_move=prev_move,
                # v159: engine truth so the helper can apply the
                # best-equals-played downgrade for BOTH sides.
                best_move_san=eval_data.get("best_move"),
                played_san=move_san,
            )
            severity = _sev.severity_user_facing
            _practical = _sev.practical
            is_forced_recapture = _sev.is_forced_recapture

            # The card ships TWO grades and they answer different questions.
            # `severity` is what we lead with; `severity_canonical` is "the
            # engine's real grade", which the UI reaches for when `severity`
            # reads good (frontend/src/lib/moveSeverity.js gradeOf). Until now
            # canonical was re-derived from raw cp_loss at the card dict
            # (_practical.canonical_tier), so it went through NONE of the
            # sanity gates `severity` goes through -- and the UI resurrected
            # every one of them. Traced on game_74fdbd74c468: m44 Qh1# is
            # checkmate, the helper returns good/good, and the card carried
            # severity_canonical="blunder", so the player is told they
            # blundered on the move that won the game. Same shape at m28 Nc4,
            # the engine's own top move, resurrected as an inaccuracy.
            #
            # The two kinds of gate have to be kept apart:
            #   a SANITY gate says the engine did not fault this move at all
            #     (best move == played, mate delivered, mate still forced,
            #      forced recapture, book move) -- canonical must follow,
            #      because the grade itself was wrong;
            #   a PRESENTATION gate says we choose not to lead with it
            #     (practical softening, the rating-band suppression below)
            #     -- canonical must NOT follow, because the grade stands and
            #     reaching past it is the whole point of that field.
            # So canonical starts from the helper's gated value, follows the
            # two sanity overrides left inline below, and is untouched by the
            # adaptive suppression at the ADAPTIVE PRIORITY block.
            severity_canonical = _sev.severity_canonical

            # Override: known opening book moves should never be flagged as inaccuracies
            if is_user and severity in ("inaccuracy", "mistake") and phase == "opening":
                if is_book_opening_move(board, move_san, idx, opening_name, cp_loss):
                    logger.info(f"[BOOK MOVE] {move_san} (cpl={cp_loss}) is a book opening move — overriding '{severity}' to 'good'")
                    severity = "good"
                    severity_canonical = "good"

            # Category 6 fix — best-move agreement sanity check. When the
            # severity classifier says mistake/inaccuracy/blunder but the
            # stored best_move EQUALS the played move, the stored cp_loss
            # is internally inconsistent (you can't lose centipawns by
            # playing the engine's top choice). Downgrade severity to
            # "good" rather than mislead the user. Source bugs:
            #   fb_4102902e3639 (Qe5 marked mistake but is engine's best)
            #   fb_5dd398d092c9 (h6 marked mistake; Parth: both moves fine)
            # v159 (2026-09-15): the downgrade itself moved INTO
            # caption_pipeline.compute_severity_for_move so opponent moves
            # get it too (it was `is_user`-only here, which is why
            # "Opponent's Nxh4 is an inaccuracy" shipped on a move the
            # engine itself plays). `severity` already reflects it; the
            # block below now only logs, preserving the existing signal.
            if _sev.played_is_mate:
                logger.info(
                    f"[SEVERITY-SANITY] move {move_san} is checkmate; "
                    f"severity forced to good"
                )
            if severity in ("inaccuracy", "mistake", "blunder"):
                _stored_best = (eval_data.get("best_move") or "").strip().rstrip("!?+#")
                _played_norm = (move_san or "").strip().rstrip("!?+#")
                if _stored_best and _stored_best == _played_norm:
                    logger.info(
                        f"[SEVERITY-SANITY] move {move_san} == stored best_move but "
                        f"severity={severity} (cpl={cp_loss}). Reclassifying as "
                        f"'forced' (best damage control in a losing position). "
                        f"Internal severity stays 'good' for downstream-consumer "
                        f"compatibility; user-facing caption surfaces via "
                        f"R14_forced_best (\"only move\")."
                    )
                    severity = "good"
                    severity_canonical = "good"
            
            fen_before = board.fen()

            # ── CONCEPT SENTENCE ──────────────────────────────────
            # The six detectors unmuted on 2026-10-17. They add one
            # sentence to the move they fired on; they never replace
            # the caption and never set a plan.
            concept_sentence = None
            if is_user:
                concept_sentence = _concept_sentence_for_move(
                    board, move_san, user_color, full_move_number, eval_data,
                    verify_correction=_correction_verifier,
                )
            
            # ─── ADAPTIVE PRIORITY ────────────────────────────────
            # Determine if this move should be fully explained based on player level
            # For lower-rated players: skip inaccuracies, focus on mistakes/blunders
            move_priority = "silent"
            from services.severity import level_softened as _level_softened
            if is_user and severity == "inaccuracy" and _level_softened(
                    severity, cp_loss, adaptive.get("min_cp_explain", 100)) == "good":
                # Below this player's threshold — treat as fine
                severity = "good"
                move_priority = "silent"
            elif is_user and severity == "inaccuracy":
                move_priority = "growth"
            elif is_user and severity in ("mistake", "blunder"):
                move_priority = "essential"
            elif not is_user and severity in ("opp_blunder", "opp_mistake"):
                move_priority = "essential"
            elif not is_user:
                move_priority = "context"
            elif severity == "good":
                move_priority = "silent"
            
            # Get PV data
            pv_after_played = eval_data.get("pv_after_played", [])
            pv_after_best = eval_data.get("pv_after_best", [])
            best_move = eval_data.get("best_move")

            # Phase 3A Hidden Opportunities: both sides are evaluated from
            # their already-stored four-ply branches. The canonical composer
            # owns chess truth; this loop only supplies actor/move context.
            # Results live solely inside the internal shadow-plan envelope.
            if game_teaching_plan_output is not None and game_id:
                try:
                    from services.game_review_shadow_runtime import (
                        evaluate_hidden_opportunity_stored_row,
                        stored_row_matches_played_move,
                    )
                    _hidden_row = next(
                        (
                            _candidate_row
                            for _candidate_row in (
                                _review_hidden_rows_by_fen.get(fen_key) or []
                            )
                            if id(_candidate_row)
                            not in _review_hidden_consumed_row_ids
                            and stored_row_matches_played_move(
                                row=_candidate_row,
                                fen_before=fen_before,
                                played_san=move_san,
                            )
                        ),
                        None,
                    )
                    if _hidden_row is None:
                        _hidden_result = {
                            "status": "missing_stored_evidence",
                        }
                    else:
                        _review_hidden_consumed_row_ids.add(id(_hidden_row))
                        _review_side_ratings = {
                            "white": _white_header_rating,
                            "black": _black_header_rating,
                        }
                        _user_side = str(user_color or "").lower()
                        if (
                            _user_side in _review_side_ratings
                            and _review_side_ratings[_user_side] is None
                        ):
                            _review_side_ratings[_user_side] = _v5_user_rating
                        _hidden_result = (
                            evaluate_hidden_opportunity_stored_row(
                                game_id=game_id,
                                user_color=user_color,
                                side_ratings=_review_side_ratings,
                                row=_hidden_row,
                            )
                        )
                    _review_hidden_opportunity_evaluations.append(
                        _hidden_result
                    )
                except Exception as _hidden_opportunity_exc:
                    logger.warning(
                        "[hidden-opportunity-shadow] evaluation failed "
                        f"for {game_id} ply {idx + 1}: "
                        f"{_hidden_opportunity_exc}"
                    )
                    _review_hidden_opportunity_evaluations.append({
                        "status": "invalid_stored_evidence",
                    })

            # v59 (2026-05-22): v58's PV-vs-stored-best reconciliation reverted.
            # The assumption "PV[0] is more reliable than stored best_move"
            # was wrong: empirically sometimes the stored best is right and PV
            # is stale (row #032 — c4 stored, Bxc3 in PV, c4 verified correct),
            # sometimes the PV is right and stored is stale (row #003 — Bxa6
            # stored, Nxe5 in PV, Nxe5 verified correct). Without re-running
            # engine inline, we can't tell which is reliable. Trust the
            # stored best for now; tackle the PV-vs-best problem with a real
            # disambiguation strategy later.

            # Build coaching based on move type
            narrative = ""
            plan = None
            future_moves = []
            highlight_squares = []
            your_plan_now = None
            needs_acknowledgment = False
            already_acknowledged = False
            acknowledgment_prompt = None
            is_best_move = False
            concept_applied = None
            
            if not is_user:
                # OPPONENT MOVE - Analyze from user's POV with proper eval data
                # Get the user's best response from the NEXT position's eval data
                user_best_response = None
                if idx + 1 < len(moves):
                    sim_board = board.copy()
                    sim_board.push(move)
                    next_fen_key = " ".join(sim_board.fen().split()[:4])
                    next_eval_data = eval_lookup.get(next_fen_key, {})
                    user_best_response = next_eval_data.get("best_move")
                
                # Use the best response in PV if available
                pv_for_analysis = [user_best_response] if user_best_response else pv_after_played
                
                # Build move history (SAN list) including this opponent
                # move — used by analyze_opponent_move to look up opening
                # theory and emit theory-grounded captions in the
                # opening phase.
                move_history_san = []
                try:
                    move_history_san = _san_history(board) + [board.san(move)]
                except Exception:
                    move_history_san = []

                narrative, your_plan_now, highlight_squares = analyze_opponent_move(
                    board, move,
                    opp_eval_before,
                    opp_eval_after,
                    pv_for_analysis,
                    user_color,
                    move_history_san=move_history_san,
                    full_move_number=full_move_number,
                )
                future_moves = pv_after_played[:3] if pv_after_played else []
                
                # Add opening introduction for early moves (only if it's a normal move)
                if idx < 10 and phase == "opening" and severity == "context":
                    from services.opening_intro import opening_intro
                    intro = opening_intro(
                        board, move, move_san,
                        move_history_san[:-1] if move_history_san else None,
                    )
                    if intro:
                        intro_name = intro.get("name")
                        intro_idea = intro.get("idea")
                        intro_hint = (
                            intro.get("hint") if user_color == "black" else None
                        )
                        
                        if intro_name and intro_idea:
                            narrative = f"{intro_name}: {intro_idea}"
                            if intro_hint:
                                your_plan_now = intro_hint
                        elif intro_name:
                            narrative = f"This is the {intro_name}. {narrative}"
                
            elif severity == "good":
                # GOOD USER MOVE - Recognize and track
                narrative, concept_applied, is_best_move = recognize_good_move(
                    board, move, best_move, cp_loss, phase, opening_data,
                    eval_before=eval_data.get("eval_before"),
                    eval_after=eval_data.get("eval_after")
                )
                
            elif is_forced_recapture:
                # FORCED RECAPTURE - Natural move
                captured = board.piece_at(move.to_square)
                narrative = f"Forced recapture — {move_san} takes back the {get_piece_name(captured) if captured else 'piece'}."
                
            else:
                # MISTAKE/INACCURACY - Extract plan
                # Candidate branches are generated by the bounded
                # analysis-time writer. A stored-review render must never
                # start an engine merely to enrich this legacy plan.
                stockfish_candidates = []
                
                plan = extract_plan_from_pv(
                    board, move, best_move,
                    pv_after_played, pv_after_best,
                    phase, opening_data, cp_loss,
                    eco_code=eco_code,
                    stockfish_candidates=stockfish_candidates
                )
                
                # ── GOLDEN RULE INJECTION ──
                # Enrich the plan's transferable_learning with phase-specific wisdom
                try:
                    from services.golden_rule_service import get_golden_rule
                    golden = get_golden_rule(
                        board=board,
                        move=move,
                        phase=phase,
                        severity=severity,
                        cp_loss=cp_loss,
                        eco_code=eco_code,
                        opening_name=opening_name,
                        best_move_san=best_move,
                        concept_type=plan.concept_type if plan else None,
                    )
                    if golden and golden.get("rule"):
                        if plan:
                            # Override generic transferable_learning with specific golden rule
                            plan.transferable_learning = golden["rule"]
                        else:
                            # No plan exists — create a minimal one with the golden rule
                            plan = ChessPlan(
                                goal="",
                                current_problem=f"{move_san} was not the best choice here.",
                                consequence="",
                                better_approach=f"{best_move} was better." if best_move else "",
                                transferable_learning=golden["rule"],
                                concept_id=f"golden_{golden.get('source', 'rule')}_{full_move_number}",
                                concept_type=golden.get("category", "general"),
                            )
                except Exception as gr_err:
                    logger.debug(f"Golden rule injection failed (non-fatal): {gr_err}")

                if plan:
                    already_acknowledged = plan.concept_id in acknowledged_concepts
                    
                    # Check how many times we've shown this concept
                    shown_count = 0
                    if db is not None:
                        try:
                            concept_doc = await db.user_concept_understanding.find_one({
                                "user_id": user_id,
                                "concept_id": plan.concept_id
                            })
                            if concept_doc:
                                shown_count = concept_doc.get("shown_count", 0)
                        except Exception:
                            pass
                    
                    if not already_acknowledged:
                        needs_acknowledgment = True
                        if shown_count >= 3:
                            acknowledgment_prompt = "Let's revisit this concept — it keeps coming up."
                        else:
                            acknowledgment_prompt = "Click 'I understand' when this is clear to you."
                    
                    narrative = generate_simple_narrative(
                        plan, move_san, best_move, cp_loss, already_acknowledged
                    )
                    future_moves = pv_after_played[:4] if pv_after_played else []
                else:
                    # Fallback narrative — severity tier, not literal
                    # pawn-count (centipawn loss != material lost).
                    if cp_loss >= 400:
                        narrative = f"{move_san} is a major mistake. {best_move} was better."
                    elif cp_loss >= 250:
                        narrative = f"{move_san} is a serious mistake. {best_move} was better."
                    else:
                        narrative = f"{move_san} is a mistake. {best_move} was better."
                    future_moves = pv_after_played[:3] if pv_after_played else []
            
            # Check weakness match — boost priority if move matches known pattern
            weakness_match = False
            weakness_count = 0
            if plan and is_user and severity in ("inaccuracy", "mistake", "blunder"):
                concept = (plan.concept_id or "").lower()
                concept_type = (plan.concept_type or "").lower()
                for weakness in adaptive.get("known_weaknesses", set()):
                    wk = weakness.lower()
                    if wk in concept or wk in concept_type or concept in wk:
                        weakness_match = True
                        weakness_count = adaptive.get("weakness_patterns", {}).get(weakness, 0)
                        if move_priority != "essential":
                            move_priority = "weakness_match"
                        break

            # ── V5 CAPTION PIPELINE ─────────────────────────────────────
            # Extractor → rules → renderer. Runs for EVERY move (user +
            # opponent). Pure-function: facts come from FEN + engine truth,
            # renderer never touches `chess`. New fields land on move_output
            # alongside the legacy `narrative`/`plan`/`highlight_squares`
            # so we can review side-by-side before retiring the dispatcher.
            # Per docs/caption_pipeline_design.md §3.
            caption_payload = {
                "caption": "",
                "rule_name": "R_FALLBACK_disabled",
                "highlight_squares": [],
                "arrows": [],
            }
            caption_primary_reason = None
            caption_principles_violated: List[Dict] = []
            principle_cue = ""
            principle_id_used: Optional[str] = None
            caption_captured_piece: Optional[str] = None
            # Initialize unconditionally so the promotion-facts block
            # below can read caption_facts safely even when the V5
            # pipeline branch didn't run (flag off, or extractor crash).
            caption_facts: Dict[str, Any] = {}
            # v100 FINAL — Mohit "completely called through a central
            # layer" 2026-05-26. V5 service per-move caption work now
            # flows through build_move_teaching_decision(). The 12
            # A-helpers + render + suppression + cue-pick + v78 fallback
            # + promotion ladder + tier classification all run inside
            # the central layer in the canonical order. Future caption-
            # pipeline changes propagate automatically.
            shape_pattern_record: Optional[Dict[str, Any]] = None
            trap_record: Optional[Dict[str, Any]] = None
            opening_record: Optional[Dict[str, Any]] = None
            _caption_tier = "NONE"
            # Mohit 2026-06-03 — bug repro: every regen on older games crashed at
            # the move_output assembly (line ~3825) with UnboundLocalError because
            # these locals were only set inside the central-pipeline try block, and
            # the except path didn't reinitialize them. Declare with defaults here
            # so the fallback path stays consistent with the success path.
            _caption_severity_word = None
            caption_captured_piece = None
            principle_cue = ""
            principle_id_used = None
            _caption_explanation = {
                "board_explanation": "",
                "player_connection": "",
                "transferable_instruction": "",
                "confidence": "silent",
                "provenance": [],
                "personal_evidence": None,
                "final_verified": False,
                "rendered_personalization": False,
                "rollout_mode": "shadow",
            }
            _exact_endgame_evidence = None
            _exact_endgame_probe_reason = "not_requested"
            _human_policy_evidence = None
            _human_policy_reason = "not_requested"
            if CAPTION_V5_PIPELINE_ENABLED and _build_move_teaching_decision is not None:
                try:
                    # SAN history (excluding current — central layer
                    # appends current internally for trap-recognition).
                    cap_history: List[str] = _san_history(board)

                    # opening_record (V5-only) — compute BEFORE central
                    # call since A9 promotion ladder reads it.
                    if match_opening_for_mover is not None:
                        try:
                            mover_color = "white" if is_white else "black"
                            opening_record = match_opening_for_mover(
                                played_san_so_far + [move_san], mover_color,
                            )
                        except Exception as _open_exc:
                            logger.info(
                                f"[opening] detect failed on move {full_move_number}: {_open_exc}"
                            )
                            opening_record = None

                    # Eval inputs (white-POV; helpers sign-flip internally).
                    if is_user:
                        _eb = eval_data.get("eval_before")
                        _ea = eval_data.get("eval_after")
                        _cpl = cp_loss
                    else:
                        _eb = opp_eval_before
                        _ea = opp_eval_after
                        _cpl = max(0, opp_cp_loss)

                    if _exact_endgame_visible_for_user and is_user:
                        _exact_probe = None
                        _stored_exact = eval_data.get("exact_endgame_evidence")
                        if _stored_exact and _ExactEndgameEvidence is not None:
                            try:
                                _candidate_exact = _ExactEndgameEvidence.from_contract(
                                    _stored_exact
                                )
                                if (
                                    " ".join(_candidate_exact.fen.split()[:4])
                                    == " ".join(chess.Board(fen_before).fen().split()[:4])
                                ):
                                    _exact_probe = _candidate_exact
                                    _exact_endgame_probe_reason = "stored_exact"
                            except Exception:
                                _exact_endgame_probe_reason = "stored_exact_rejected"
                        if (
                            _exact_probe is None
                            and _exact_endgame_probe_reason == "not_requested"
                        ):
                            _exact_endgame_probe_reason = (
                                "stored_evidence_missing"
                            )
                        if _exact_probe is not None:
                            _exact_endgame_evidence = _exact_probe.contract_dict()

                    _inputs = _CaptionMoveInputs(
                        fen_before=fen_before,
                        played_san=move_san,
                        mover_is_user=bool(is_user),
                        mover_is_white=bool(is_white),
                        user_color=user_color,
                        full_move_number=full_move_number,
                        move_history_san=cap_history,
                        prev_move_san=(cap_history[-1] if cap_history else None),
                        prev_user_line=None if is_user else _prev_user_line,
                        best_move_san=best_move,
                        eval_before_cp=_eb,
                        eval_after_cp=_ea,
                        cp_loss=int(_cpl or 0),
                        pv_after_played=pv_after_played or [],
                        pv_after_best=pv_after_best or [],
                        opp_eval_before=opp_eval_before,
                        opp_eval_after=opp_eval_after,
                        opp_cp_loss=int(opp_cp_loss or 0),
                        eco_code=eco_code,
                        opening_name=opening_name,
                        prev_move_uci=(prev_move.uci() if prev_move else None),
                        best_move_uci=(eval_data.get("best_move_uci") or None),
                        user_rating=_v5_user_rating,
                        cognitive_gap=eval_data.get("cognitive_gap"),
                        player_motif_threads=_v5_player_caption_context.get("player_motif_threads"),
                        player_opening_threads=_v5_player_caption_context.get("player_opening_threads"),
                        player_concept_threads=_v5_player_caption_context.get("player_concept_threads"),
                        strong_openings=_v5_player_caption_context.get("strong_openings") or set(),
                        player_identity=_v5_player_caption_context.get("player_identity"),
                        session_focus=_v5_player_caption_context.get("session_focus"),
                        player_context_shadow_only=True,
                        exact_endgame_evidence=_exact_endgame_evidence,
                        candidate_caption_evidence=eval_data.get(
                            "candidate_caption_evidence"
                        ),
                        game_san_after=_game_sans[idx + 1:],
                    )
                    if is_user:
                        _prev_user_line = (fen_before, [move_san, *(pv_after_played or [])])
                    _state = _CaptionCrossMoveState(
                        fired_principles=set(principles_fired_this_game),
                        fired_state_keys=set(state_keys_fired_this_game),
                        active_trap=active_trap,
                        active_trap_setup_completed_by_user=active_trap_setup_completed_by_user,
                        active_trap_step_cursor=active_trap_step_cursor,
                        prev_user_eval_after=prev_user_eval_after,
                        conductor_threads_pulled=conductor_threads_pulled_this_game,
                    )
                    # ONE FACE. The renderer asks the framework for the
                    # finished card and renders it. It does not call the
                    # rule cascade, does not look up the framework's own
                    # sentence, and does not choose between them.
                    #
                    # Mohit, when I reported that six writers still
                    # produced one page after the facts side shipped: "six
                    # writers, no man, no, clearly mentioned." The
                    # precedence was still here, which is what made this a
                    # renderer that arbitrated between three faces.
                    from services.framework import decide as _fw_decide
                    _decision = _fw_decide(
                        _inputs, _state,
                        shapes_fired_this_game=shapes_fired_this_game,
                        bs_recent_window=_bs_recent_window,
                        game_trap_fires=game_trap_fires,
                        eval_lookup=eval_lookup,
                        move_evaluations=move_evaluations,
                        opening_record=opening_record,
                        severity_override=severity,
                    )

                    # Unpack into V5 locals (move_output / P2 / polish read these).
                    caption_facts = _decision.debug_facts
                    # The LLM caption, if the analysis wrote one for this move.
                    #
                    # Mohit 2026-10-22: "the answer for caption is LLM based,
                    # now". It is written ONCE at analysis time from the
                    # engine's own facts (services/move_purposes ->
                    # services/llm_caption) and stored on the move, so nothing
                    # calls a model here.
                    #
                    # It may only REPLACE the text. The rule cascade still
                    # runs, and everything else the decision carries --
                    # arrows, highlights, best_move_arrows, the facts -- is
                    # untouched. Arrows are drawn from pv_after_played and
                    # Mohit asked for them to stay exactly as they are.
                    #
                    # When the analysis refused the LLM caption (it invented a
                    # fact, came back empty, or had nothing to write from) the
                    # deterministic caption stands. A refusal is never
                    # silence.
                    # Already settled by the face above, so there is no
                    # second winner to pick here.
                    _llm_cap = ("LLM_CAPTION" in
                                (_decision.text.rule_name or "")) or None
                    caption_payload = {
                        "caption": _decision.text.caption,
                        "rule_name": _decision.text.rule_name,
                        "highlight_squares": _decision.visual.highlight_squares,
                        "arrows": _decision.visual.arrows,
                        # Belongs to board_before + the best move, NOT to the
                        # position this card renders. Shipped separately so it
                        # can only be drawn where it is true.
                        "best_move_arrows": _decision.visual.best_move_arrows,
                        "best_move_arrows_fen": _decision.visual.best_move_arrows_fen,
                    }
                    caption_primary_reason = caption_facts.get("primary_reason")
                    caption_captured_piece = caption_facts.get("captured_piece_type")
                    caption_principles_violated = caption_facts.get("principles_violated") or []
                    principle_cue = _decision.teaching_meta.principle_cue or ""
                    principle_id_used = caption_facts.get("principle_id_used")
                    # A board-verified cue names a specific piece; only keep it
                    # when the caption the PLAYER will read is about that piece.
                    # The pipeline checks this too, but V5 can replace the
                    # caption after the decision returns (facts:/distilled:
                    # rules), so the pipeline's check can pass on text that is
                    # then discarded — game c7f3400f m12 kept a trapped-knight
                    # cue on an even-trade caption that way.
                    _cue_anchor = caption_facts.get("principle_cue_anchor_square")
                    if principle_cue and _cue_anchor:
                        if str(_cue_anchor) not in (caption_payload.get("caption") or ""):
                            principle_cue = ""
                            principle_id_used = None
                    shape_pattern_record = _decision.shape_pattern_record
                    trap_record = _decision.trap_record
                    _caption_tier = _decision.teaching_meta.caption_tier
                    # Mohit 2026-05-31: capture R12's chosen severity word
                    # so the Lab board badge stays in sync with the
                    # caption text. Field is None for non-R12 captions
                    # (R15 good-move, opening intro, silent).
                    _caption_severity_word = _decision.teaching_meta.caption_severity_word
                    _caption_explanation = asdict(_decision.explanation)
                    if _decision.coach_line_moves:
                        _coach_line_moves_for_iter = list(
                            _decision.coach_line_moves
                        )
                        _coach_line_length_hint_for_iter = (
                            _decision.coach_line_length_hint
                            or len(_coach_line_moves_for_iter)
                        )
                    elif is_user and (cp_loss or 0) >= PUNISHMENT_LINE_MIN_CP:
                        # The punishment line for OUR OWN mistakes.
                        #
                        # build_move_teaching_decision only builds a coach line
                        # for OPPONENT mistakes (its gate is `not is_user AND
                        # opp_cp_loss >= 30`), so a user mistake reached the
                        # card with coach_line_moves=None and
                        # coach_line_length_hint=None -- and the review UI has
                        # three ways to find a line, all of which then fail:
                        # no trap, no coach line, and the pv_after_best branch
                        # needs the hint it never got. So the board sat still
                        # on exactly the moves a player most wants explained.
                        #
                        # Every existing branch also animates pv_after_BEST --
                        # the line where you play well. What answers "why was
                        # my move bad" is pv_after_PLAYED: what the opponent
                        # does to you. Nothing read it.
                        #
                        # Found on eb189840 move 8 (Nf3, -191cp), where the
                        # loss is seven forced captures netting a pawn --
                        # Nxb5 Bxf6 Nxc3 Bxe7 Nxd1 Bxd8 Nxb2. No single piece
                        # hangs (SEE is 0 on every one), so the arrow builders
                        # correctly drew nothing and no sentence could carry
                        # it either. Played out on the board it is obvious.
                        _pv_played_line = [
                            str(x).strip()
                            for x in (eval_data.get("pv_after_played") or [])
                            if str(x or "").strip()
                        ][:PUNISHMENT_LINE_MAX_PLIES]
                        if _pv_played_line:
                            # Stop where the punishment lands, not at the cap.
                            # The hang detector already named the square if a
                            # piece is simply lost; punishment_line_end turns
                            # that into a ply, and falls back to the last
                            # capture when no detector fired.
                            _end = punishment_line_end(
                                _pv_played_line,
                                caption_facts.get("played_hangs_square"),
                            )
                            if _end is not None:
                                _pv_played_line = _pv_played_line[: _end + 1]
                            # Lead with the played move: the UI animates from
                            # fen_before, so the line must start with what was
                            # actually played or the board jumps a move ahead.
                            _coach_line_moves_for_iter = (
                                [move_san] + _pv_played_line
                            )
                            _coach_line_length_hint_for_iter = len(
                                _coach_line_moves_for_iter
                            )
                    _exact_endgame_evidence = _decision.exact_endgame_evidence
                    if (
                        _human_policy_for_user
                        and is_user
                        and _decision.teaching_meta.has_teaching_content
                    ):
                        if _v5_user_rating is None or _v5_opponent_rating is None:
                            _human_policy_reason = "missing_measured_rating"
                        else:
                            _human_context = _HumanMoveContext(
                                fen=fen_before,
                                player_elo=int(_v5_user_rating),
                                opponent_elo=int(_v5_opponent_rating),
                                time_control=_pgn_time_control,
                                history_uci=tuple(
                                    history_move.uci()
                                    for history_move in board.move_stack
                                ),
                                clock_seconds=None,
                                clock_fraction=None,
                                move_number=full_move_number,
                            )
                            _human_evidence = None
                            _stored_human = eval_data.get("human_policy_evidence")
                            if (
                                _stored_human
                                and _HumanPolicyEvidence is not None
                                and _human_policy_matches_context is not None
                            ):
                                try:
                                    _candidate_human = _HumanPolicyEvidence.from_contract(
                                        _stored_human
                                    )
                                    if _human_policy_matches_context(
                                        _candidate_human, _human_context
                                    ):
                                        _human_evidence = _candidate_human
                                        _human_policy_reason = "stored_evidence"
                                    else:
                                        _human_policy_reason = "stored_evidence_mismatch"
                                except Exception:
                                    _human_policy_reason = "stored_evidence_rejected"
                            if (
                                _human_evidence is None
                                and _human_policy_reason == "not_requested"
                            ):
                                _human_policy_reason = (
                                    "stored_evidence_missing"
                                )
                            if _human_evidence is not None:
                                _human_policy_evidence = _human_evidence.contract_dict()
                                _decision.human_policy_evidence = _human_policy_evidence
                    principles_fired_last_move = set(_decision.state_mutations.fired_principles_added)

                    # ─── DATA-RICHNESS (Mohit 2026-05-27) ──────────────
                    # Persist the coach-move + Socratic teaching that the
                    # central layer auto-derives for EVERY move, so the
                    # review surface is as data-rich as PWC. coach_extras
                    # fires on opponent moves (narrate them like coach
                    # moves); socratic_extras fires on user mistakes
                    # (narrative + question + hint). Both are None on
                    # moves that don't qualify — stored only when present.
                    _coach_extras = _decision.coach_extras
                    if _coach_extras is not None:
                        caption_facts["coach_move_coaching"] = {
                            "move_san": _coach_extras.move_san,
                            "explanation": _coach_extras.explanation,
                            "plan": _coach_extras.plan,
                            "threats": list(_coach_extras.threats or []),
                            "teaching_point": _coach_extras.teaching_point,
                            "hint_for_user": _coach_extras.hint_for_user,
                            "opponent_opportunity": _coach_extras.opponent_opportunity,
                            "v2_intent": _coach_extras.v2_intent,
                            "v2_label": _coach_extras.v2_label,
                        }
                    _socratic_extras = _decision.socratic_extras
                    if _socratic_extras is not None:
                        caption_facts["socratic_coaching"] = {
                            "narrative": _socratic_extras.narrative,
                            "plan": _socratic_extras.plan,
                            "question": _socratic_extras.question,
                            "hint": _socratic_extras.hint,
                        }

                    # Apply state mutations to V5 game-state vars.
                    principles_fired_this_game.update(_decision.state_mutations.fired_principles_added)
                    state_keys_fired_this_game.update(_decision.state_mutations.fired_state_keys_added)
                    active_trap = _decision.state_mutations.active_trap_after
                    active_trap_setup_completed_by_user = _decision.state_mutations.active_trap_setup_completed_by_user_after
                    active_trap_step_cursor = _decision.state_mutations.active_trap_step_cursor_after
                except Exception as _caption_exc:
                    # Downgraded warning → info after audit noise: these
                    # fire predictably on PGN ↔ eval-data drift games
                    # (small corpus subset). The wrapper returns silent
                    # caption; only debugging needs every entry logged.
                    logger.info(
                        f"[caption_v5] move {full_move_number} {move_san} "
                        f"extract/render failed: {_caption_exc}"
                    )
                    # An EMPTY caption here hands the card to a floor that
                    # does not know what the move cost, and that floor reads
                    # cp as 0 and reaches for its friendliest line. Mohit
                    # 2026-10-20, on his own game, move 7, badged Mistake:
                    #
                    #     "a calm move on a mistake, what the hell?"
                    #
                    # The card said "A calm move that keeps their position
                    # solid." about a 100cp mistake, and on move 16 of the
                    # same game about a move that threw away 952cp. The
                    # fallback tier IS gated -- `if cp < _GOOD_CP` -- but the
                    # gate is useless when extraction crashed, because the
                    # facts it reads are gone and cp defaults to zero.
                    #
                    # Measured over 3,000 games: 984 calm captions, 3 of them
                    # on moves losing 100cp or more. Rare, and the two worst
                    # are 952cp and 337cp -- praise on a game-losing move.
                    #
                    # cp_loss is still in hand here, so say something true
                    # instead of nothing. We do not know WHY the move was
                    # bad -- that is what crashed -- so the sentence claims
                    # nothing about the board, only what the engine already
                    # settled.
                    _crash_cp = int(_cpl or 0)
                    if _crash_cp >= 300:
                        _crash_text = ("This move gave a lot away. "
                                       "Compare it with the engine's line "
                                       "below.")
                    elif _crash_cp >= 100:
                        _crash_text = ("This move cost you something. "
                                       "Compare it with the engine's line "
                                       "below.")
                    else:
                        _crash_text = ""
                    caption_payload = {
                        "caption": _crash_text,
                        "rule_name": "R_FALLBACK_extractor_crashed",
                        "highlight_squares": [],
                        "arrows": [],
                    }
                    caption_primary_reason = None
                    caption_principles_violated = []

            # Adapt the exact central decision. The planner never reads the
            # FEN or reinterprets a caption, and only promoted observation
            # evidence can survive the adapter's authorization gate.
            if is_user and _decision is not None and _review_shadow_observations:
                try:
                    from services.game_review_shadow_runtime import adapt_review_event
                    _review_pair = adapt_review_event(
                        decision=_decision,
                        observation=_review_shadow_observations.get(full_move_number, {}),
                        game_id=game_id,
                        ply=idx + 1,
                        move_number=full_move_number,
                        san=move_san,
                        turned_the_game=bool(_turning) and _turning.get("fen_before") == eval_data.get("fen_before"),
                    )
                    if _review_pair is not None:
                        _review_event, _review_feature = _review_pair
                        _review_shadow_events.append(_review_event)
                        _review_shadow_features[_review_event.event_id] = _review_feature
                        _review_event_contract = _review_event.contract_dict()
                        if (
                            _inputs is not None
                            and _decision.cause is not None
                        ):
                            _candidate_context_by_event_id[
                                _review_event.event_id
                            ] = {
                                "row": eval_data,
                                "inputs": _inputs,
                                "cause": _decision.cause,
                                "output_index": len(decryption_data),
                            }
                        if _review_event.reflection_eligible:
                            try:
                                from services.review_reflection_service import (
                                    build_review_event_reflection_prompt,
                                )
                                _review_prompt = (
                                    build_review_event_reflection_prompt(
                                        _review_event,
                                        fen_before=fen_before,
                                        user_move=move_san,
                                        best_move=best_move or "",
                                        rating=_v5_user_rating or 1200,
                                        cp_loss=cp_loss or 0,
                                        move_number=full_move_number,
                                    )
                                )
                                _review_prompt_contract = (
                                    _review_prompt.public_dict()
                                )
                            except Exception as _review_prompt_exc:
                                logger.warning(
                                    "[personalized-review-shadow] reflection "
                                    "prompt failed for %s ply %s: %s",
                                    game_id,
                                    idx + 1,
                                    _review_prompt_exc,
                                )
                except Exception as _review_event_exc:
                    logger.warning(
                        "[personalized-review-shadow] event adaptation failed "
                        f"for {game_id} ply {idx + 1}: {_review_event_exc}"
                    )

            # Build move output
            prev_move = move
            last_capture = prev_capture  # theirs: this move's own is for the next card
            prev_capture = chess.square_name(move.to_square) if board.is_capture(move) else None
            last_taken, prev_taken = prev_taken, just_taken_by(board, move)
            board.push(move)

            # Track user's eval_after for opponent blunder detection
            if is_user:
                prev_user_eval_after = eval_data.get("eval_after")

            # v100 FINAL: append played SAN to game-wide history for
            # opening / trap matchers on subsequent moves.
            played_san_so_far.append(move_san)

            # v72 (2026-05-23) — P2 detector memory: collect pattern-
            # miss events. Captures user mistakes where a known catalog
            # pattern (queen_fork, attack_with_tempo, etc.) fired. We
            # build the event docs here while caption_facts is fully
            # populated; bulk-insert happens at the end of the game.
            # Gate: user mistake (is_user + cp_loss>=100 + best != played)
            # — matches the existing detector-firing gate.
            if (is_user and best_move and best_move != move_san
                    and (cp_loss or 0) >= 100 and user_id):
                try:
                    from services.pattern_catalog import resolve_pattern_ids
                    from services.pattern_event_logger import build_event
                    _pattern_ids = resolve_pattern_ids(caption_facts)
                    for _pid in _pattern_ids:
                        pattern_miss_events.append(build_event(
                            user_id=user_id,
                            game_id=game_id or "",
                            move_number=full_move_number,
                            move_san=move_san,
                            best_move_san=best_move,
                            pattern_id=_pid,
                            outcome="miss",
                            cp_loss=cp_loss or 0,
                            fen_before=fen_before,
                            detector_versions={"v5_coaching": V5_COACHING_VERSION},
                        ))
                    # 2026-09-22 — the LAST WIRE for forks. Deliberately
                    # NOT a V5_COACHING_VERSION bump: this writes EVENTS,
                    # not captions, so forcing every stored review to
                    # re-render would buy nothing. Existing games pick
                    # these up on re-analysis.
                    #
                    # resolve_pattern_ids only ever emits a fork from
                    # `queen_fork_sub_kind`, which is set by
                    # simulate_queen_fork_with_check: queen only, and only
                    # with check. Measured against 2,500 Lichess `fork`
                    # puzzles rated 600-1500, that is 26.4% of forks --
                    # knight forks alone are 42% and were invisible to
                    # coaching entirely. user_pattern_events held 3,850
                    # queen_fork and 4,925 queen_fork_capture_with_check
                    # rows and ZERO knight, rook, bishop or pawn forks, so a
                    # player who never spots a knight fork produced no
                    # signal at all.
                    #
                    # build_fork_proof has covered all five piece types with
                    # independent payoff verification the whole time; it was
                    # wired to the admin review page and nothing else. This
                    # is the wire, not a new detector.
                    #
                    # Emitted only when no queen_fork id already fired, so
                    # the same move is never counted as two missed forks.
                    if not any(str(_p).startswith("queen_fork")
                               for _p in _pattern_ids):
                        try:
                            import chess as _chess
                            from services.fork_puzzle_proof import (
                                build_fork_proof,
                            )
                            _bundle = build_fork_proof(
                                _chess.Board(fen_before), move_san, best_move,
                                list(pv_after_best or []), cp_loss or 0,
                            )
                            if _bundle and getattr(
                                    getattr(_bundle, "verifier", None),
                                    "verified", False):
                                pattern_miss_events.append(build_event(
                                    user_id=user_id,
                                    game_id=game_id or "",
                                    move_number=full_move_number,
                                    move_san=move_san,
                                    best_move_san=best_move,
                                    pattern_id="missed_fork",
                                    outcome="miss",
                                    cp_loss=cp_loss or 0,
                                    fen_before=fen_before,
                                    detector_versions={
                                        "v5_coaching": V5_COACHING_VERSION,
                                        "fork_proof": getattr(
                                            _bundle, "quality_id", None),
                                    },
                                ))
                        except Exception as _fork_exc:
                            logger.info(
                                f"[pattern_events] fork proof failed "
                                f"m{full_move_number} {move_san}: {_fork_exc}"
                            )
                except Exception as _patt_exc:
                    logger.info(
                        f"[pattern_events] collect failed m{full_move_number} "
                        f"{move_san}: {_patt_exc}"
                    )

            # v73 (2026-05-23) — P2 phase 2 HIT detection. When the
            # user played the engine's best move AND that move triggers
            # a position-based catalog pattern (queen_fork, clearance,
            # attack_with_tempo, etc.), log a "hit" event. Only
            # position-based detectors run here — contrastive ones
            # (un_developing, knight_on_rim, etc.) are inherently miss
            # concepts and are excluded by is_hit_eligible(). With
            # both hits and misses tracked, insights can now say
            # "you understand X (3 hits, 1 miss)" instead of only
            # "you've missed X N times".
            if (is_user and best_move and move_san == best_move
                    and user_id):
                try:
                    from services.pattern_catalog import detect_position_patterns
                    from services.pattern_event_logger import build_event
                    _hit_ids = detect_position_patterns(
                        fen_before=fen_before,
                        best_move_san=best_move,
                        pv_after_best=pv_after_best,
                        user_color=user_color,
                        eval_before_cp=eval_data.get("eval_before"),
                        shape_pattern_id=caption_facts.get("shape_pattern_id"),
                        trap_context_name=caption_facts.get("trap_context_name"),
                    )
                    for _pid in _hit_ids:
                        pattern_miss_events.append(build_event(
                            user_id=user_id,
                            game_id=game_id or "",
                            move_number=full_move_number,
                            move_san=move_san,
                            best_move_san=best_move,
                            pattern_id=_pid,
                            outcome="hit",
                            cp_loss=cp_loss or 0,
                            fen_before=fen_before,
                            detector_versions={"v5_coaching": V5_COACHING_VERSION},
                        ))
                except Exception as _hit_exc:
                    logger.info(
                        f"[pattern_events] hit collect failed m{full_move_number} "
                        f"{move_san}: {_hit_exc}"
                    )

            # Verified canonical concept opportunity. Unlike the legacy
            # pattern adapter, this records the principle's aligned move set,
            # explicit unknown outcomes, and strict mastery authorization.
            if is_user and principle_id_used and user_id:
                try:
                    from services.detector_quality import (
                        QualitySurface,
                        is_authorized,
                        principle_quality_id,
                    )
                    from services.pattern_event_logger import build_event

                    _principle_event = next(
                        (
                            event for event in caption_principles_violated
                            if event.get("principle_id") == principle_id_used
                        ),
                        {},
                    )
                    _aligned = [
                        str(move).replace("+", "").replace("#", "")
                        for move in (_principle_event.get("aligned_moves_offered") or [])
                    ]
                    _played_normalized = move_san.replace("+", "").replace("#", "")
                    _affirms = _played_normalized in _aligned
                    if _affirms and (cp_loss or 0) < 100:
                        _concept_outcome = "hit"
                    elif _aligned and not _affirms and (cp_loss or 0) >= 100:
                        _concept_outcome = "miss"
                    else:
                        _concept_outcome = "unknown"

                    _quality_id = principle_quality_id(principle_id_used)
                    _verification = caption_facts.get("caption_verification") or {}
                    _tracker_proof = _principle_event.get("tracker_proof") or {}
                    _tracker_authorized = (
                        is_authorized(_quality_id, QualitySurface.MASTERY)
                        and bool(caption_facts.get("verified"))
                        and _verification.get("verdict") == "pass"
                        and _tracker_proof.get("verdict") == "pass"
                        and bool(_tracker_proof.get("detector_version"))
                        and bool(_tracker_proof.get("verifier_version"))
                    )
                    pattern_miss_events.append(build_event(
                        user_id=user_id,
                        game_id=game_id or "",
                        move_number=full_move_number,
                        move_san=move_san,
                        best_move_san=best_move or "",
                        pattern_id=principle_id_used,
                        concept_id=principle_id_used,
                        outcome=_concept_outcome,
                        opportunity=bool(_aligned),
                        tracker_eligible=_tracker_authorized,
                        cp_loss=cp_loss or 0,
                        fen_before=fen_before,
                        detector_versions={"v5_coaching": V5_COACHING_VERSION},
                        evidence={
                            "engine_endorsement": _principle_event.get("engine_endorsement"),
                            "aligned_moves_offered": _aligned,
                            "fact_evidence": _principle_event.get("evidence") or {},
                            "facts_verified": bool(caption_facts.get("verified")),
                            "caption_verification": _verification,
                            "tracker_proof": _tracker_proof,
                        },
                        authority=(
                            "verified_caption_principle"
                            if _tracker_authorized
                            else "caption_principle_observation"
                        ),
                        quality_id=_quality_id,
                        detector_version=str(
                            _tracker_proof.get("detector_version") or "unpromoted"
                        ),
                        verifier_version=str(
                            _tracker_proof.get("verifier_version") or "unknown"
                        ),
                    ))
                except Exception as _concept_event_exc:
                    logger.info(
                        f"[concept_events] collect failed m{full_move_number} "
                        f"{move_san}: {_concept_event_exc}"
                    )

            # v67 LLM polish layer (Mohit 2026-05-22): pre-compute a
            # GPT-4.1-mini-polished version of the deterministic caption.
            # Stored alongside; UI uses polished when present, falls back
            # to base otherwise. Gated on user-mistake-tier captions only
            # to keep latency bounded (LLM call adds ~500ms-1s/move).
            caption_llm_polished: Optional[str] = None
            if (allow_llm_polish and is_user and (cp_loss or 0) >= 100
                    and caption_payload.get("caption")):
                try:
                    from services.v5_llm_polish import (
                        polish_caption_async, llm_may_write)
                    # The model is only let near the cards it is good at.
                    # Measured over 316 mistake cards: on a quiet position
                    # under 300cp its claims survive the board 96% of the
                    # time, and on a mechanical blunder 48%, where it
                    # invents `piece_on_square` and `free_when_defended`.
                    # See llm_may_write for the full distribution.
                    if llm_may_write(
                            best_move_san=best_move,
                            fen_before=fen_before,
                            cp_loss=cp_loss):
                        caption_llm_polished = await polish_caption_async(
                            facts=caption_facts,
                            base_caption=caption_payload["caption"],
                            pattern_family=caption_payload.get("rule_name"),
                        )
                except Exception as _polish_exc:
                    logger.info(
                        f"[llm_polish] move {full_move_number} {move_san} "
                        f"failed: {_polish_exc}"
                    )

            # Mohit 2026-06-03 — authored caption override lookup.
            # Reads from the `authored_caption_overrides` collection,
            # keyed by (game_id, move_number, move_san). Populated by
            # backend/scripts/authoring_apply_safe_subset.py from
            # Parth's strict-gated authoring submissions.
            #
            # When a hit exists, the override REPLACES the rendered
            # caption text (both caption and caption_llm). Engine-
            # truth fields (severity, cp_loss, fen, etc.) stay
            # computed from the pipeline — only the user-facing
            # text changes. This keeps the audit trail intact while
            # letting human-authored prose ship in place of the
            # templated version.
            #
            # Cheap: single indexed lookup per move; falls through
            # silently on any error so the pipeline never breaks.
            try:
                if game_id:
                    _override = await db.authored_caption_overrides.find_one(
                        {
                            "game_id": game_id,
                            "move_number": full_move_number,
                            "move_san": move_san,
                        },
                        {"_id": 0, "caption": 1, "source_feedback_id": 1},
                    )
                    if _override and (_override.get("caption") or "").strip():
                        _override_text = _override["caption"].strip()
                        logger.info(
                            f"[authored_override] m{full_move_number} {move_san} "
                            f"replaced via {_override.get('source_feedback_id')}"
                        )
                        # Override both surfaces — the V5 service reads
                        # caption_llm preferentially when present.
                        caption_payload["caption"] = _override_text
                        caption_llm_polished = _override_text
            except Exception as _override_err:
                logger.warning(
                    f"[authored_override] lookup failed for m{full_move_number} "
                    f"{move_san}: {_override_err}"
                )

            # Verified-detector loop (2026-06-11). RIGHT-OR-SILENT: a flagged
            # USER move ships its detector caption ONLY if the claim VERIFIES
            # against board + engine line (caption_claim_verifier). If it can't
            # be verified, the detector ABSTAINS and the narrator writes the why.
            # Every abstention is logged to a file (the training queue for the
            # next detector). Runs AFTER authored overrides (human override wins).
            try:
                from services.narrator_fallback import narrate_why, needs_narrator
                from services.caption_claim_verifier import verify as _verify_claim
                from services.caption_facts import extract_primary_reason
                # The card's own grade, not raw centipawns: a move this card
                # calls good must not get a narrator "why it was bad" or the
                # mistake floor. Same rule as framework.decide.
                from services.severity import is_fault_grade as _is_fault_grade
                _flagged = (is_user and (cp_loss or 0) >= 30
                            and _is_fault_grade(severity))
                if _flagged:
                    _pr = extract_primary_reason(caption_facts or {})
                    _ok, _note = _verify_claim(caption_facts or {}, _pr)
                    _has_cap = bool((caption_payload.get("caption") or "").strip())
                    # ABSTAIN when: the rendered caption is a filler/fallback rule
                    # (R16/R_FALLBACK/principle — the caption text is NOT a real why,
                    # even if extract_primary_reason finds some other verifiable fact),
                    # OR the claim doesn't verify, OR the caption is empty.
                    _is_filler = needs_narrator(caption_payload.get("caption"),
                                                caption_payload.get("rule_name"),
                                                cp_loss, is_user)
                    if _is_filler or (not _ok) or (not _has_cap):
                        # ABSTAIN -> log + narrator
                        try:
                            import json as _json
                            with open("/app/backend/data/caption_abstentions.jsonl",
                                      "a", encoding="utf-8") as _af:
                                _af.write(_json.dumps({
                                    "game_id": game_id, "move_number": full_move_number,
                                    "move_san": move_san,
                                    "fen": (caption_facts or {}).get("fen_before"),
                                    "cp_loss": cp_loss,
                                    "category": (_pr or {}).get("category"),
                                    "verify_note": _note,
                                    "detector_caption": caption_payload.get("caption"),
                                    "rule_name": caption_payload.get("rule_name"),
                                }, default=str) + "\n")
                        except Exception:
                            pass
                        # `allow_llm_polish=False` means no model at all. The
                        # narrator used to ask one anyway, held back only by
                        # an env value.
                        _nar = None if not allow_llm_polish else narrate_why(
                            fen=(caption_facts or {}).get("fen_before") or "",
                            move=move_san,
                            evaluation=((caption_facts or {}).get("severity_canonical")
                                        or (caption_facts or {}).get("severity")
                                        or "mistake"),
                            cp_loss=cp_loss or 0,
                            best=(caption_facts or {}).get("best_move_san") or "",
                            pv_best=(caption_facts or {}).get("pv_after_best") or [],
                            pv_played=(caption_facts or {}).get("pv_after_played") or [],
                        )
                        # The narrator hallucinates ~15% even fed engine truth (m14
                        # "queen on b6/no recapture"; scale test). VERIFY its claim
                        # against the board before shipping — right-or-silent on the
                        # narrator side too. Fail -> drop -> HOLD (re-narrate offline).
                        if _nar:
                            try:
                                from services.narrator_claim_verifier import verify_caption as _verify_narr
                                _nviol = _verify_narr(_nar, {
                                    "fen_before": (caption_facts or {}).get("fen_before"),
                                    "move_san": move_san,
                                    "is_user_move": is_user,
                                    "best_move_san": (caption_facts or {}).get("best_move_san"),
                                    "pv_after_played": (caption_facts or {}).get("pv_after_played") or [],
                                })
                                if _nviol:
                                    _nar = None  # narrator failed verification -> HOLD
                            except Exception:
                                pass
                        if _nar:
                            caption_payload["caption"] = _nar
                            caption_payload["rule_name"] = (
                                (caption_payload.get("rule_name") or "") + "→NARRATOR"
                            )
                            caption_llm_polished = _nar
                        else:
                            # Narrator unavailable OR failed verification -> HOLD
                            # (don't ship a bad caption) + flag the move for re-run.
                            try:
                                import json as _json2
                                with open("/app/backend/data/caption_held_moves.jsonl",
                                          "a", encoding="utf-8") as _hf:
                                    _hf.write(_json2.dumps({
                                        "game_id": game_id,
                                        "move_number": full_move_number,
                                        "move_san": move_san,
                                        "fen": (caption_facts or {}).get("fen_before"),
                                    }, default=str) + "\n")
                            except Exception:
                                pass
                            # Narrator gone -> don't ship silence. Honest
                            # deterministic mistake-floor. Still logged above for a
                            # real why later. Memory feedback_coverage_is_first_class.
                            try:
                                from services.caption_fallback_tiers import tier23_caption
                                _fl_cap, _fl_rule = tier23_caption(
                                    caption_facts or {}, flagged_mistake=True)
                            except Exception:
                                _fl_cap, _fl_rule = "", ""
                            _existing = (caption_payload.get("caption") or "").strip()
                            # NEVER clobber an existing real caption (e.g. an opening
                            # intro) with the generic floor. Only overwrite when the
                            # floor is a genuine mistake-callout (real mistake) or when
                            # there is no existing caption at all.
                            if _existing and _fl_rule != "R_TIER_mistake_floor":
                                caption_payload["rule_name"] = (
                                    (caption_payload.get("rule_name") or "") + "→HELD")
                            else:
                                caption_payload["caption"] = _fl_cap or _existing
                                caption_payload["rule_name"] = (
                                    (caption_payload.get("rule_name") or "")
                                    + ("→HELD_FLOOR" if _fl_cap else "→HELD")
                                )
            except Exception as _nar_err:
                logger.info(f"[verified_loop] m{full_move_number} {move_san} "
                            f"skipped: {_nar_err}")

            # Law: every recommended reply needs its WHY. Many opp-positional templates
            # (knight_on_rim, un_developing, pawn_heavy, ...) end with a bare
            # "Play {reply}." Append the derived why in ONE place rather than editing
            # each template. feedback_explain_why_recommended_move_good.
            try:
                _rwhy = (caption_facts or {}).get("opp_user_reply_why")
                _rply = (caption_facts or {}).get("user_best_reply_san")
                if _rwhy and _rply:
                    _capt = caption_payload.get("caption") or ""
                    _bare = f"Play {_rply}."
                    # Anywhere in the caption, not only at the end. The
                    # say-better backstop appends "They missed X -- it ..."
                    # AFTER this sentence, so on Mohit's e6 card the text
                    # read "...Play h4. They missed Bg7 -- ..." and an
                    # endswith test could never fire. The why was computed
                    # and thrown away: correct code reaching nothing, which
                    # is the failure shape this path keeps producing.
                    if _bare in _capt:
                        _grown = _capt.replace(
                            _bare, f"Play {_rply} — it {_rwhy}.", 1)
                        from services.caption_config import (
                            MAX_CAPTION_WORDS as _RW_CAP)
                        if len(_grown.split()) <= _RW_CAP:
                            caption_payload["caption"] = _grown
            except Exception:
                pass

            # Verify-then-ship: NEVER ship a caption that fails the per-FEN claim
            # verifier. Caught 12 pre-existing R12 'captures-the-undefended-X' /
            # 'leaves-your-piece-undefended' claims where the square is actually
            # defended. A caption that makes a false claim is replaced by the
            # verified deterministic floor (true 'X was the stronger move', no
            # fabricated tactic). Memory feedback_verify_rendered_output_always.
            try:
                _final_cap = (caption_payload.get("caption") or "").strip()
                if _final_cap:
                    from services.narrator_claim_verifier import verify_caption as _vc
                    from services.caption_fallback_tiers import tier23_caption as _t23
                    _vfacts = {
                        "move_san": move_san,
                        "fen_before": (caption_facts or {}).get("fen_before"),
                        "fen_after": (caption_facts or {}).get("fen_after"),
                        "is_user_move": is_user,
                        "cp_loss": abs(int((caption_facts or {}).get("cp_loss") or 0)),
                        "best_move_san": (caption_facts or {}).get("best_move_san"),
                        "pv_after_played": (caption_facts or {}).get("pv_after_played") or [],
                        "pv_after_best": (caption_facts or {}).get("pv_after_best") or [],
                        # Let the verifier read the EVIDENCE for who is mating
                        # instead of inferring it from the prose. Without this
                        # it falls back to "a user move that mentions mate must
                        # mean our best move mates" and softens away every
                        # caption about a mate the opponent delivers.
                        "mate_threat_evidence": (caption_facts or {}).get(
                            "mate_threat_evidence"),
                        # A named trap's own line, replayed to checkmate.
                        "trap_line_mate": bool(
                            ((trap_record or {}).get("lesson") or {}).get("ends_in_mate")),
                    }
                    if _vc(_final_cap, _vfacts):
                        _safe, _ = _t23(caption_facts or {}, flagged_mistake=True)
                        if _safe and not _vc(_safe, _vfacts):
                            caption_payload["caption"] = _safe
                            caption_payload["rule_name"] = (
                                (caption_payload.get("rule_name") or "") + "→VERIFY_SOFTENED")
            except Exception:
                pass

            # P3 cross-move missed-opportunity (the moat): track a
            # principle-bearing engine best move the user keeps declining and
            # call out the RECURRENCE / the moment they finally play it. All
            # claims are engine/board truth (best move + board principle), so
            # this is verify-safe. Memory feedback_coverage_is_first_class.
            _passed_up = ""
            try:
                if is_user:
                    _bp = (caption_facts or {}).get("best_move_principle")
                    _best = (caption_facts or {}).get("best_move_san")
                    # short verb phrases that fit both pawn pushes and piece moves
                    _pp = {"center": "taking the center", "develop": "developing a piece",
                           "castle": "getting castled", "rook_open_file": "taking the open file"}
                    if _missed_opp and move_san == _missed_opp.get("best_san"):
                        # finally played the move they'd been passing up, and
                        # it is still a good one
                        if int(cp_loss or 0) < 70:
                            _ph = _pp.get(_missed_opp.get("principle"), "the strong move")
                            caption_payload["caption"] = (
                                f"You finally play {move_san}, the move you had been missing. "
                                f"It takes their {chess.piece_name(chess.Board(fen_before).piece_type_at(move.to_square) or chess.PAWN)}. Good."
                                if "x" in move_san else
                                f"You finally play {move_san} — {_ph}, the plan you had been "
                                f"missing. Good.")
                            caption_payload["rule_name"] = (
                                (caption_payload.get("rule_name") or "") + "→XMOVE_FINALLY")
                        _missed_opp = None
                    elif (_bp in _pp and _best and _best != move_san
                          and int(cp_loss or 0) >= 70):
                        if _missed_opp and _missed_opp.get("best_san") == _best:
                            # The card keeps its own reason; this is added last.
                            _missed_opp["count"] += 1
                            _n = _missed_opp["count"]
                            _passed_up = (
                                f"You passed up {_best} on your last move too." if _n == 2 else
                                f"That is {['three', 'four', 'five'][_n - 3]} moves in a row "
                                f"without {_best}." if _n < 6 else "")
                        else:
                            _missed_opp = {"best_san": _best, "principle": _bp, "count": 1}
                    else:
                        _missed_opp = None
            except Exception:
                pass

            # A published coach study for this position replaces the
            # explanation, last of all, so no later rewrite can undo it. Only
            # on a card that calls the move a fault (the study answers "why was
            # this bad?") and only for the side the study was written for.
            _caption_source = None
            try:
                if _published_studies:
                    from services.why_queue import (
                        COACH_STUDY_SOURCE as _COACH_STUDY,
                        card_arrows_from_study as _study_arrows,
                        card_caption_from_study as _study_caption,
                        position_key as _why_key,
                        study_fits_viewer as _study_fits,
                    )
                    from services.severity import is_fault_grade as _is_fault_grade_s
                    _study = _published_studies.get(_why_key(fen_before, move_san))
                    _grade = str(severity or "").replace("opp_", "", 1)
                    if (_study and _is_fault_grade_s(_grade)
                            and _study_fits(_study, opponent=not is_user)):
                        _studied_cap = _study_caption(
                            caption_payload.get("caption"), _study["reason"], move_san,
                            mover_is_user=is_user)
                        caption_payload["caption"] = _studied_cap
                        caption_llm_polished = _studied_cap
                        caption_payload["rule_name"] = (
                            (caption_payload.get("rule_name") or "") + "→COACH_STUDY")
                        _arr = _study_arrows(_study)
                        if _arr:
                            caption_payload["arrows"] = _arr
                        _caption_source = _COACH_STUDY
            except Exception as _study_err:
                logger.warning(f"[coach_study] m{full_move_number} {move_san} skipped: {_study_err}")

            # A card that teaches a named trap -- the bait, what taking it runs
            # into, the safe reply, the honest cost -- is complete as written.
            # The rewrites below (one reason per card, the opponent's arrows,
            # the tactic sentence) would swap its last sentence for the
            # engine's "Nf6 was better", which is true and teaches nothing
            # about the trap the student is looking at. Mohit 2026-12-13 on
            # Nd4 in the Blackburne Shilling: "the caption should teach it well".
            if (_caption_source is None
                    and ((trap_record or {}).get("lesson"))
                    and str(caption_payload.get("caption") or "").startswith((
                        f"{move_san} sets the ", f"{move_san} takes the bait in the ",
                        f"{move_san} takes your bait in the "))):
                _caption_source = "trap_lesson"

            # v100 FINAL: _caption_tier set inside central call above
            # from _decision.teaching_meta.caption_tier.

            # Defect fix (2026-08-04, audit found 34 real instances): the
            # R12_blunder "user_winning_position" variant deliberately
            # softens the CAPTION TEXT to "X is fine — you're still
            # winning" when the user is clearly winning (cp_loss < 250,
            # per Mohit 2026-05-21 — scolding a still-crushing position as
            # "a mistake" is misleading). But is_mistake/priority were
            # never downgraded to match, so the same move could show a
            # "fine" caption alongside an "essential priority mistake"
            # flag — an internally contradictory record. Reuse the exact
            # same boolean the caption pipeline used to render that text
            # (caption_facts["user_is_winning"], not a re-derived
            # threshold, so this can never drift out of sync with the
            # caption itself). severity stays untouched — the move still
            # counts correctly for cognitive_gap/stats purposes; only the
            # user-facing "is this an alarm" flags change.
            _winning_position_reframe = bool(
                is_user
                and severity in ("mistake", "blunder")
                and (cp_loss or 0) < 250
                and (caption_facts or {}).get("user_is_winning")
            )

            # An opponent card's arrows follow the words it ships with. Every
            # text rewrite above -- the stored model caption, the
            # verify-softened sentence -- happens after the pipeline chose
            # the arrows for its own words (repick_opponent_arrows, 2026-11-13).
            # A published coach study brings its own arrows and is left alone.
            if not is_user and _caption_source is None:
                try:
                    from services.caption_pipeline import repick_opponent_arrows
                    caption_payload["arrows"] = repick_opponent_arrows(
                        caption_payload.get("arrows"),
                        chosen_for=getattr(
                            getattr(_decision, "visual", None),
                            "arrows_chosen_for", None),
                        final_text=caption_payload.get("caption"),
                        fen_before=fen_before,
                        played_san=move_san,
                        caption_facts=caption_facts or {},
                        pv_after_played=_inputs.pv_after_played,
                        cp_loss=_inputs.cp_loss,
                        their_best_san=best_move,
                    )
                except Exception as _repick_err:        # noqa: BLE001
                    logger.info(
                        f"[opp_arrows] m{full_move_number} {move_san} "
                        f"kept the pipeline's arrows: {_repick_err}")
                # Still nothing on the board under a mistake badge: name our
                # best answer and draw it, both from one board-proved source
                # (opponent_answer_named; Mohit 2026-11-13, "best of both").
                try:
                    _opp_grade = str(severity_canonical or severity or "").replace("opp_", "", 1)
                    _cap_now = str(caption_payload.get("caption") or "").strip()
                    if (_opp_grade in ("mistake", "serious", "blunder")
                            and _cap_now and not caption_payload.get("arrows")):
                        from services.caption_pipeline import opponent_answer_named
                        from services.caption_config import MAX_CAPTION_WORDS
                        _ans, _ans_arrows = opponent_answer_named(
                            fen_before=fen_before, played_san=move_san,
                            caption_facts=caption_facts or {},
                            pv_after_played=_inputs.pv_after_played,
                            caption_text=_cap_now,
                        )
                        if (_ans and _ans_arrows and len(
                                (_cap_now + " " + _ans).split()) <= MAX_CAPTION_WORDS):
                            caption_payload["caption"] = _cap_now + " " + _ans
                            caption_payload["arrows"] = _ans_arrows
                            caption_payload["rule_name"] = (
                                (caption_payload.get("rule_name") or "")
                                + "→ANSWER_NAMED")
                except Exception as _ans_err:           # noqa: BLE001
                    logger.info(
                        f"[opp_answer] m{full_move_number} {move_san} "
                        f"skipped: {_ans_err}")

            # A proved tactic leads the card (2026-11-13; scopes
            # observation_detectors and caption_from_board_meaning). On a fault
            # card, when a board prover confirms the move missed or allowed a
            # fork, mate, free piece, discovered attack, pin or skewer that
            # happens on the move itself, the caption says exactly that, from
            # the prover's own pieces and squares, and keeps the card's lesson
            # ending (or the tactic's own). Arrows come from the same squares.
            # A published coach study keeps its own words.
            # A win given away as a draw is the lesson of the card: nothing
            # below may replace it (game 46 of the saved set: 55.Kxf2
            # stalemates and the card said only "You missed a forced mate").
            _drew_a_win = "STALEMATE_LEAD" in (caption_payload.get("rule_name") or "")
            if (is_user and idx == len(moves) - 1 and _pgn_result == "1/2-1/2"
                    and board.is_repetition(3)
                    and (eval_data.get("eval_before") or 0)
                    * (1 if user_color == "white" else -1) >= 300):
                from services.caption_pipeline import lead_with_the_repetition
                caption_payload["caption"] = lead_with_the_repetition(
                    move_san, (_inputs.best_move_san if _inputs is not None else None)
                    or best_move)
                caption_payload["rule_name"] = (
                    (caption_payload.get("rule_name") or "") + "→REPETITION_LEAD")
                _drew_a_win = True
            if _caption_source is None and not _drew_a_win:
                try:
                    _tg_grade = str(severity_canonical or severity or "").replace("opp_", "", 1)
                    if _tg_grade in ("mistake", "serious", "blunder") and _inputs is not None:
                        from services.move_observation_deriver import _tactic_tags_for
                        from services.tactic_caption import (
                            describe, lesson_for, pick_tag, what_the_capture_costs)
                        from services.caption_pipeline import _ends_with_lesson
                        _tg_tags = _tactic_tags_for({
                            "fen_before": fen_before, "move": move_san,
                            "best_move": _inputs.best_move_san or best_move,
                            "pv_after_best": list(_inputs.pv_after_best or []),
                            "pv_after_played": list(_inputs.pv_after_played or []),
                            "cp_loss": _inputs.cp_loss,
                        })
                        _tg = pick_tag(_tg_tags, (caption_facts or {}).get("move_story"))
                        if _tg is not None:
                            _tg_sentence, _tg_arrows = describe(
                                _tg, fen_before=fen_before, played_san=move_san,
                                mover_is_user=bool(is_user),
                                better_san=(_inputs.best_move_san or best_move),
                                line=([_tg.get("move")] + list(_inputs.pv_after_best or [])
                                      if _tg.get("kind") == "missed"
                                      else list(_inputs.pv_after_played or [])),
                                just_taken=last_taken)
                            if (not _tg_sentence and is_user and _tg.get("kind") == "allowed"
                                    and _tg.get("motif") == "free_piece"):
                                # describe() found the piece was not free: say
                                # what the capture really costs instead.
                                _cost = what_the_capture_costs(
                                    fen_before, move_san, list(_inputs.pv_after_played or []))
                                _then = _inputs.best_move_san or best_move
                                if _cost and _then:
                                    _old = str(caption_payload.get("caption") or "")
                                    _at = _old.find(f"{_then} was better")
                                    caption_payload["caption"] = (
                                        f"{_cost} " + (_old[_at:] if _at >= 0
                                                       else f"{_then} was better."))
                                    caption_payload["rule_name"] = (
                                        (caption_payload.get("rule_name") or "")
                                        + "→WHAT_IT_COSTS")
                            if _tg_sentence:
                                _old = str(caption_payload.get("caption") or "").strip()
                                # Drop the v247 answer line; the tactic says it better.
                                _old = _old.split(" Your best answer is ")[0].strip()
                                _last = _old.rsplit(". ", 1)[-1] if _old else ""
                                # The old lesson was written for the old words: a piece
                                # that was paid for keeps the lesson about counting.
                                _lesson = lesson_for(_tg, _tg_sentence)
                                if (_old and _ends_with_lesson(_old)
                                        and (_tg.get("motif") != "free_piece"
                                             or "free piece" in _tg_sentence)):
                                    _lesson = _last
                                caption_payload["caption"] = (
                                    _tg_sentence + (" " + _lesson if _lesson else "")).strip()
                                # A missed tactic that cannot be redrawn on the
                                # board the card shows keeps the card's own
                                # picture (31...Ng1+ lost a correct arrow without this).
                                if _tg_arrows:
                                    caption_payload["arrows"] = _tg_arrows
                                caption_payload["rule_name"] = (
                                    (caption_payload.get("rule_name") or "")
                                    + f"→TACTIC_{_tg['kind'].upper()}_{_tg['motif'].upper()}")
                except Exception as _tg_err:            # noqa: BLE001
                    logger.info(
                        f"[tactic_caption] m{full_move_number} {move_san} "
                        f"skipped: {_tg_err}")

            # One reason per card (2026-12-10). Last, because every rewrite of
            # the caption is above: the tag, the coach's question, the Why
            # button and the arrows follow the words this card ships with
            # (services/card_reason.py). Mohit on 23.Qc3 of 93caa134: the
            # caption and the Why explained different things.
            _card_reason = None
            if is_user:
                try:
                    from services.card_reason import (
                        aligned_question, allowed_topics, already_decided, free_move,
                        a_stalemate_trap, it_was_already_decided,
                        mate_on_the_card, reword, what_each_move_leaves)
                    from services.severity import is_fault_grade as _cr_is_fault
                    if _cr_is_fault(severity_canonical or severity):
                        _rule_now = caption_payload.get("rule_name") or ""
                        _proved = None
                        if (_caption_source is None and not _drew_a_win
                                and "TACTIC_" not in _rule_now
                                and not _rule_now.startswith("R01_")):
                            _proved = free_move(
                                fen_before, move_san,
                                (_inputs.best_move_san if _inputs is not None else None)
                                or best_move,
                                list(pv_after_played or []))
                        if _proved:
                            caption_payload["caption"] = _proved["caption"]
                            caption_payload["arrows"] = _proved["arrows"]
                            caption_payload["rule_name"] = _rule_now + "→FREE_MOVE"
                            caption_llm_polished = None
                            principle_cue, principle_id_used = "", None
                            _question = {"narrative": _proved["idea"], "plan": "",
                                         "question": _proved["question"],
                                         "hint": _proved["hint"]}
                        else:
                            _said = reword(
                                caption_payload.get("caption"),
                                fen_before=fen_before, played_san=move_san,
                                best_san=(_inputs.best_move_san if _inputs is not None
                                          else None) or best_move,
                                pv_after_played=pv_after_played or [],
                                pv_after_best=pv_after_best or [],
                                last_capture=last_capture,
                            ) if _caption_source is None and (
                                (caption_payload.get("caption") or "").strip()
                                or "DECIDED_SILENT" not in _rule_now) else None
                            if _said:
                                caption_payload["caption"] = _said["caption"]
                                caption_llm_polished = None
                                if _said["arrows"] is not None and (
                                        _said["kind"] or not caption_payload.get("arrows")):
                                    caption_payload["arrows"] = _said["arrows"]
                                caption_payload["rule_name"] = (
                                    _rule_now + "→REASON_"
                                    + str(_said["kind"] or "none").upper())
                            _eb, _ea = what_each_move_leaves(eval_data, user_color)
                            _better_san = (_inputs.best_move_san if _inputs is not None
                                           else None) or best_move
                            _mate = mate_on_the_card(
                                caption_payload.get("caption"), _eb, _ea,
                                fen_before=fen_before, played_san=move_san,
                                best_san=_better_san, pv_after_played=pv_after_played or [],
                            ) if _caption_source is None and not _drew_a_win else None
                            _even = already_decided(
                                caption_payload.get("caption"), _eb, _ea,
                                played_san=move_san, best_san=_better_san,
                            ) if _caption_source is None and not _mate else None
                            if _mate:
                                caption_payload["caption"], caption_payload["arrows"] = _mate
                                caption_llm_polished = None
                                caption_payload["rule_name"] = (
                                    (caption_payload.get("rule_name") or "") + "→FORCED_MATE")
                            if _even:
                                caption_payload["caption"] = _even
                                caption_llm_polished = None
                                caption_payload["rule_name"] = (
                                    (caption_payload.get("rule_name") or "") + "→DECIDED_BOTH_WAYS")
                            _question = aligned_question(
                                caption_payload.get("caption"),
                                (caption_facts or {}).get("socratic_coaching"))
                        _trap = a_stalemate_trap(
                            fen_before=fen_before, played_san=move_san,
                            best_san=best_move, pv_after_played=pv_after_played or [],
                        ) if _caption_source is None and not _drew_a_win else None
                        if _trap:
                            caption_payload["caption"], caption_payload["arrows"] = _trap
                            caption_llm_polished = None
                            caption_payload["rule_name"] = (
                                (caption_payload.get("rule_name") or "") + "→STALEMATE_TRAP")
                        _won_or_lost = it_was_already_decided(
                            caption_payload.get("caption"),
                            *what_each_move_leaves(eval_data, user_color),
                        ) if _caption_source is None and not _drew_a_win else None
                        if _won_or_lost:
                            caption_payload["caption"] = _won_or_lost
                            caption_llm_polished = None
                            caption_payload["rule_name"] = (
                                (caption_payload.get("rule_name") or "") + "→DECIDED_SAID")
                        from services.card_parts import note_that_agrees, tags_that_disagree
                        if not _proved:
                            _question = note_that_agrees(
                                caption_payload.get("caption"), _question,
                                played_san=move_san, best_san=best_move)
                        if caption_facts is not None:
                            caption_facts["socratic_coaching"] = _question
                        _card_reason = {
                            "kind": (_proved or {}).get("kind"),
                            "topics": ([] if _proved else
                                       allowed_topics(caption_payload.get("caption"))),
                            "badge": (_proved or {}).get("badge"),
                            "why": (_proved or {}).get("why"),
                            "hide_tags": tags_that_disagree(
                                caption_payload.get("caption"), move_san),
                        }
                    elif (_caption_source is None and move_san != best_move
                          and str(best_move or "").endswith("#")
                          and not move_san.endswith("#")):
                        # Still winning by mate, so not graded a mistake; a
                        # checkmate left on the board is never left unsaid
                        # ("Wins by force" alone hid it, R152).
                        from services.card_reason import still_mates_but_missed_one
                        _mate = still_mates_but_missed_one(
                            fen_before=fen_before, played_san=move_san, best_san=best_move,
                            mate_info=eval_data.get("mate_info"), user_color=user_color,
                        ) or (None if (caption_payload.get("caption") or "").strip()
                              else mate_on_the_card(
                                  "", None, None, fen_before=fen_before,
                                  played_san=move_san, best_san=best_move))
                        if _mate:
                            caption_payload["caption"], caption_payload["arrows"] = _mate
                            caption_payload["rule_name"] = (
                                (caption_payload.get("rule_name") or "") + "→FORCED_MATE")
                except Exception as _cr_err:            # noqa: BLE001
                    logger.warning(
                        f"[card_reason] m{full_move_number} {move_san} skipped: {_cr_err}")

            if _caption_source is None and last_taken:
                from services.tactic_caption import say_took_back
                _took_back = say_took_back(
                    caption_payload.get("caption"), move_san, last_taken)
                if _took_back:
                    caption_payload["caption"] = _took_back
                    caption_llm_polished = None
                    caption_payload["rule_name"] = (
                        (caption_payload.get("rule_name") or "") + "→TOOK_BACK")

            # Last word on a piece called free (2026-12-13): every sentence
            # that says a piece is free, has nothing guarding it or is taken
            # for nothing must hold over the whole stored line
            # (services/piece_claims.py, line_balance.lost_or_not). a51c794e
            # 16.Rxc5 read "your rook on c5 has nothing guarding it, and their
            # bishop takes it"; four moves on, the student had a rook back.
            if _caption_source is None and (caption_payload.get("caption") or "").strip():
                try:
                    from services.piece_claims import hold_caption
                    from services.severity import is_fault_grade as _hc_is_fault
                    # An opponent's move has no line of its own; the line
                    # stored after the student's move goes on through it.
                    _hc_pv = list(pv_after_played or [])
                    if (not is_user and not _hc_pv and _prev_user_line
                            and len(_prev_user_line[1]) > 1
                            and _prev_user_line[1][1] == move_san):
                        _hc_pv = list(_prev_user_line[1][2:])
                    _held = hold_caption(
                        caption_payload.get("caption"), fen_before=fen_before,
                        played_san=move_san,
                        best_san=(_inputs.best_move_san if _inputs is not None else None)
                        or best_move,
                        pv_after_played=_hc_pv,
                        pv_after_best=list(pv_after_best or []),
                        reader_is_mover=bool(is_user),
                        ask=bool(is_user) and _hc_is_fault(severity_canonical or severity))
                    if _held is not None:
                        caption_payload["caption"] = _held
                        caption_llm_polished = None
                        caption_payload["rule_name"] = (
                            (caption_payload.get("rule_name") or "") + "→FREE_PIECE_HELD")
                        if _held == f"Your opponent played {move_san}.":
                            # Its one claim did not hold. Name our answer.
                            from services.caption_pipeline import opponent_answer_named
                            _ans, _ans_arrows = opponent_answer_named(
                                fen_before=fen_before, played_san=move_san,
                                caption_facts=caption_facts or {}, pv_after_played=_hc_pv,
                                caption_text=_held)
                            if _ans and _ans_arrows:
                                caption_payload["caption"] = f"{_held} {_ans}"
                                caption_payload["arrows"] = _ans_arrows
                except Exception as _hc_err:            # noqa: BLE001
                    logger.warning(
                        f"[piece_claims] m{full_move_number} {move_san} skipped: {_hc_err}")

            if _passed_up and _caption_source is None:
                caption_payload["caption"] = " ".join(
                    s for s in ((caption_payload.get("caption") or "").strip(), _passed_up) if s)
                caption_llm_polished = None
                caption_payload["rule_name"] = (
                    (caption_payload.get("rule_name") or "") + "→XMOVE_AGAIN")
            if (not is_user and _caption_source is None
                    and not (caption_payload.get("caption") or "").strip()):
                from services.card_reason import they_missed_mate
                _theirs = they_missed_mate(
                    (_inputs.best_move_san if _inputs is not None else None) or best_move,
                    fen_before=fen_before, played_san=move_san,
                    before_cp=opp_eval_before, after_cp=opp_eval_after, loss=opp_cp_loss)
                if _theirs:
                    caption_payload["caption"], caption_payload["arrows"] = _theirs
                    caption_payload["rule_name"] = (
                        (caption_payload.get("rule_name") or "") + "→THEY_MISSED_MATE")

            # One grade on a card: the words never say "mistake" over a "good".
            if is_user and severity == "good" and _caption_source is None:
                from services.card_reason import no_mistake_on_a_good_move
                _as_graded = no_mistake_on_a_good_move(
                    caption_payload.get("caption"), move_san, best_move)
                if _as_graded:
                    caption_payload["caption"] = _as_graded
                    caption_llm_polished = None
                    caption_payload["rule_name"] = (
                        (caption_payload.get("rule_name") or "") + "→AS_GRADED")
                _caption_severity_word = None            # the badge follows the grade
            elif is_user and _caption_source is None:
                from services.caption_pipeline import _extract_caption_severity_word
                from services.card_reason import words_of_the_grade
                _as_graded = words_of_the_grade(
                    caption_payload.get("caption"), move_san, severity)
                if _as_graded:
                    caption_payload["caption"] = _as_graded
                    caption_llm_polished = None
                    _caption_severity_word = _extract_caption_severity_word(_as_graded)

            move_output = {
                "move_number": full_move_number,
                "move_san": move_san,
                "is_user_move": is_user,
                "card_reason": _card_reason,
                "is_white": is_white,
                "fen_before": fen_before,
                "fen_after": board.fen(),
                "phase": phase,
                "opening_name": opening_name,

                # Evaluation - include opponent eval data too
                "cp_loss": cp_loss if is_user else opp_cp_loss,
                "eval_before": eval_data.get("eval_before") if is_user else opp_eval_before,
                "eval_after": eval_data.get("eval_after") if is_user else opp_eval_after,
                "best_move_san": best_move,
                # Threaded for the deterministic PV tactical analyzer so it
                # can explain why the best move works (material gained,
                # forks, defender deflection, etc.) instead of relying on
                # the LLM narrator to guess the reason.
                "best_move_uci": eval_data.get("best_move_uci", ""),
                "pv_after_best": pv_after_best,
                # v70 (2026-05-23): "Play this line" UI in Review.
                # `trap_line_full` is the curated step records (move +
                # explanation) when a trap fires — preferred over raw
                # pv_after_best because the per-step text is hand-
                # authored. `coach_line_length_hint` tells the frontend
                # how many plies of pv_after_best to play back when no
                # trap_line is present.
                "trap_line_full": _trap_steps_for_iter if is_user else None,
                "coach_line_length_hint": _coach_line_length_hint_for_iter,
                # v78.4 — explicit list of SAN moves to animate. Set
                # on opp mistakes/blunders (where pv_after_best can't
                # serve as the line — opp positions have no engine
                # eval entry, so pv_after_best is empty). When set,
                # frontend prefers this over the pv_after_best slice.
                "coach_line_moves": _coach_line_moves_for_iter,
                # The opponent's best reply to the played move — the
                # PUNISHMENT line. Stockfish computes this for bad
                # moves (mistake/blunder/inaccuracy in stockfish_service
                # lines 628-640) but until now it was dropped on the
                # floor instead of carried forward. Captions need it
                # to teach WHY a blunder is bad (the threat that
                # follows), not just WHAT the better move was. Mohit
                # feedback fb_eb1d11ba227f.
                "pv_after_played": pv_after_played,
                "severity": severity,
                "is_mistake": (
                    severity in ("mistake", "blunder", "opp_blunder", "opp_mistake")
                    and not _winning_position_reframe
                ),

                # v96 (2026-05-25) — Tier B Q1: practical severity from
                # win-probability delta + decisiveness-change overlay.
                # Consumers reading the move record (caption renderer,
                # admin/captions UI, future home-intelligence aggregation)
                # can pick the practical tier when softening the harshness
                # of "is a mistake" on still-winning positions, OR the
                # canonical tier for hard-data audits.
                "severity_practical": _practical.practical_tier,
                # The GATED canonical tier, not _practical.canonical_tier.
                # _practical recomputes the tier from raw cp_loss and knows
                # nothing about the sanity gates, so reading it here handed the
                # UI a grade the pipeline had already withdrawn. See the note
                # at the `severity_canonical = _sev.severity_canonical` line.
                "severity_canonical": severity_canonical,
                "mover_winprob_before": round(_practical.mover_winprob_before, 3),
                "mover_winprob_after": round(_practical.mover_winprob_after, 3),
                "mover_winprob_delta": round(_practical.winprob_delta, 3),
                "mover_state_before": _practical.state_before,
                "mover_state_after": _practical.state_after,
                "decisiveness_changed": _practical.decisiveness_changed,
                "stayed_winning": _practical.stayed_winning,
                
                # Adaptive priority
                "priority": ("context" if _winning_position_reframe else move_priority),
                "weakness_match": weakness_match,
                "weakness_count": weakness_count if weakness_match else None,
                
                # ── LEGACY PROSE FIELDS RETIRED ─────────────────
                # narrative / plan.{goal,current_problem,consequence,
                # better_approach,transferable_learning,concept_id,
                # concept_type} / your_plan_now / future_moves are no
                # longer emitted. The frontend reads its move-by-move
                # text from the new V5 caption pipeline via the
                # /coach/decryption/per-move/{game_id} endpoint, which
                # sources from `caption` below. Per memory rule
                # `feedback_v5_caption_rewrite_no_patches.md`: ship the
                # new pipeline end-to-end, drop the legacy prose.
                #
                # Engine candidate moves (just the SAN list) are kept
                # on plan.candidate_moves so the click-to-see-line UI
                # still works — those aren't prose, they're an
                # interactive game-tree feature.
                "narrative": "",
                "plan": (
                    {
                        "goal": None,
                        "current_problem": None,
                        "consequence": None,
                        "better_approach": None,
                        "transferable_learning": None,
                        "concept_id": None,
                        "concept_type": None,
                        "candidate_moves": plan.candidate_moves,
                    }
                    if plan and plan.candidate_moves else None
                ),
                "future_moves": [],
                "highlight_squares": highlight_squares,

                # Concept-acknowledgment loop retired with the legacy
                # transferable_learning surface (frontend JSX deleted).
                "needs_acknowledgment": False,
                "already_acknowledged": False,
                "acknowledgment_prompt": None,
                "concept_id": None,
                "concept_type": None,

                "your_plan_now": None,

                # Good move tracking — concept_applied is the only
                # legacy "good move" string we leave in; renderer
                # doesn't surface it but other lab consumers may.
                "is_best_move": is_best_move,
                "concept_applied": concept_applied,
                # One sentence from a promoted concept detector, plus the
                # principle it teaches. None on most moves, None for every
                # detector that has not earned caption grade, and None when
                # the caption above already made the same point -- measured at
                # 6 of 35 sentences before this guard, all of them "you took
                # the middle" under a caption that had just said so.
                "concept_sentence": (
                    None
                    if (concept_sentence
                        and _concept_idea_already_said(
                            caption_payload.get("rule_name"),
                            concept_sentence.get("skill_id")))
                    else concept_sentence
                ),

                # ── NEW V5 CAPTION PIPELINE (the only text source) ─
                # Per docs/caption_pipeline_design.md. Frontend reads
                # via /coach/decryption/per-move/{game_id}.
                "caption": caption_payload["caption"],
                # LLM-polished version (v67) — None when polish failed or
                # the move wasn't gated for polish. Caller prefers this
                # when non-empty, falls back to `caption`.
                "caption_llm": caption_llm_polished,
                "rule_name": caption_payload["rule_name"],
                "caption_arrows": caption_payload["arrows"],
                # "coach_study" when a published why-queue study wrote the
                # caption; the card labels it and hides the Why button.
                "caption_source": _caption_source,
                # The verdict, stored so it can be read on the card rather
                # than only inside a render. Mohit 2026-10-07: "give me the
                # stockfish paths for the mistakes, somewhere there on the UI,
                # so i can write the algorithm for you... like opportunity or
                # punishment lines for both user and opponent."
                #
                # Both engine lines (pv_after_played, pv_after_best) and
                # best_move_san were already stored; only the classification
                # and the material arithmetic behind it were not, so the one
                # thing you could not check from the card was WHY it decided
                # what it decided.
                "move_story": caption_facts.get("move_story"),
                "move_story_detail": caption_facts.get("move_story_detail"),
                # One short sentence per ply of each engine line, plus the
                # square where a piece dies on that step. Mohit 2026-10-08:
                # "can we write short sentences there, like bishop sacrifices
                # on h7 and then checks king, king takes back, fork" and "the
                # piece that is under attack should have a red background...
                # so we see that this is gone". Arrows show WHERE; a player
                # who cannot already see the tactic cannot read WHAT off three
                # lines. Computed here, from the board, so the claims are the
                # same ones the arrows are drawn from.
                "line_steps": _v5_line_steps(
                    fen_before, move_san, best_move,
                    pv_after_played, pv_after_best,
                    mover_is_user=bool(is_user),
                ),
                # Whether this card is one the board should animate at all.
                # Mohit's rule, and the only thing the review page gates on.
                "tactic_trigger": _v5_tactic_trigger(fen_before, best_move),
                "caption_highlight_squares": caption_payload["highlight_squares"],
                # The "what if I played X?" picture, with the FEN it is true
                # of. The review page draws it only on that board.
                "best_move_arrows": caption_payload.get("best_move_arrows") or [],
                "best_move_arrows_fen": caption_payload.get("best_move_arrows_fen") or "",
                "caption_facts_primary_reason": caption_primary_reason,
                # Proof status from the central post-render verifier. New
                # concept events require verdict=pass before mastery can move.
                "caption_verification": caption_facts.get("caption_verification"),
                # Teaching layer — list of evidence dicts, one per
                # firing principle. Grows as detectors are shipped
                # one-by-one per feedback_design_clean_code_leaky.md.
                # Audit script reads this; renderer integration is a
                # later commit once enough detectors are live.
                "caption_facts_principles_violated": caption_principles_violated,
                # Captured piece type (pawn/knight/bishop/rook/queen/None).
                # Surfaced from caption_facts so the LLM caption generator
                # can name what was actually taken instead of guessing
                # "won a pawn". Parth flagged exd6 captioned "won a pawn"
                # when actually a knight was captured.
                "captured_piece_type": caption_captured_piece,
                # Teaching cue — highest-priority principle's
                # endorsement-tiered cue string. Frontend renders this
                # as a separate italic line under the main caption so
                # the diagnosis + the named-principle habit stay
                # visually distinct.
                "principle_cue": principle_cue,
                "principle_id_used": principle_id_used,
                # Stage 4 causal/personal contract.  This is generated by the
                # same central decision as PWC.  While rollout is shadow-only,
                # `player_connection` can be audited but
                # `rendered_personalization` remains false.
                "caption_explanation": _caption_explanation,
                "exact_endgame_evidence": _exact_endgame_evidence,
                "exact_endgame_probe_reason": _exact_endgame_probe_reason,
                "human_policy_evidence": _human_policy_evidence,
                "human_policy_reason": _human_policy_reason,

                # ── CAPTION CLASSIFICATION (v86) ─────────────────────
                # Per Mohit 2026-05-25: many context/silent captions
                # are observations of what the user can already see
                # on the board ("Nc3. Develops naturally, prepares e4")
                # rather than actual teaching. Surface the classifier's
                # tier so consumers can tell narration from lesson:
                #   HIGH — names a tactical/strategic concept the user
                #          should LEARN (mate, pin, fork, named trap,
                #          opening curriculum, principle violation).
                #   MID  — concrete chess observation (threat, capture,
                #          check, opening pawn push, development).
                #   LOW  — generic engine-speak fallback to be improved.
                #   NONE — no caption / no variant matched.
                # has_teaching_content is the boolean shortcut: True
                # only when tier == "HIGH". Computed via _caption_tier
                # local set just above the output dict.
                "caption_tier": _caption_tier,
                "has_teaching_content": _caption_tier == "HIGH",

                # ── Caption severity word (Mohit 2026-05-31) ──────
                # R12-chosen severity for the rendered caption text
                # (blunder / mistake / inaccuracy / None). Frontend
                # board badge derives from this so badge color +
                # caption text always agree. None for non-R12
                # captions (R15 good, opening intro, silent).
                "caption_severity_word": _caption_severity_word,

                # ── TIER 3 shape pattern (visual danger language) ─
                # At most one pattern per move; once-per-game suppression.
                # Frontend renders pattern_name as a callout under the
                # caption, with pattern_desc on hover/expansion and
                # target squares for board highlighting.
                "shape_pattern_id":   shape_pattern_record["pattern_id"] if shape_pattern_record else None,
                "shape_pattern_name": shape_pattern_record["pattern_name"] if shape_pattern_record else None,
                "shape_pattern_desc": shape_pattern_record["pattern_desc"] if shape_pattern_record else None,
                "shape_pattern_mover": shape_pattern_record["mover"] if shape_pattern_record else None,
                "shape_pattern_targets": shape_pattern_record["targets"] if shape_pattern_record else [],
                "shape_pattern_executing_move": shape_pattern_record["executing_move"] if shape_pattern_record else None,

                # ── Trap recognition (data/traps.json) ─────────────
                # Set on the move that completes a known trap setup, and on
                # subsequent moves that follow the authored trap_line.
                # Fields nested under one dict to keep the move record clean.
                "trap": trap_record,

                # ── Opening curriculum match (data/opening_curriculum.json) ─
                # Set when the mover's played-move prefix matches an opening's
                # setup_order ≥ 3 steps. Carries name, summary, golden_rules.
                "opening": opening_record,

                # ── DATA-RICHNESS coaching extras (Mohit 2026-05-27) ─
                # Same teaching the live PWC surface shows, now available
                # in review too (the central layer auto-derives both for
                # every qualifying move). coach_move_coaching fires on
                # opponent moves (narrate them like coach moves);
                # socratic_coaching fires on user mistakes (narrative +
                # Socratic question + hint). None on moves that don't
                # qualify. Per [[one-source-of-truth-for-coaching]].
                "coach_move_coaching": caption_facts.get("coach_move_coaching"),
                "socratic_coaching": caption_facts.get("socratic_coaching"),
                # Default-off review contracts. The API removes these from
                # the legacy move list and exposes them only through the
                # verified Phase 5 projection when the server flag is on.
                "teachable_event": _review_event_contract,
                "reflection_prompt": _review_prompt_contract,
            }

            decryption_data.append(move_output)
            
            # Update concept shown count
            if (
                persist_learning_side_effects
                and plan
                and needs_acknowledgment
                and db is not None
            ):
                try:
                    # ONCE PER GAME, not once per render.
                    #
                    # This was a bare $inc, and it runs in the RENDERER --
                    # so every background re-analysis and every batch
                    # re-render counted as another "showing", while the
                    # user-facing review route passes
                    # persist_learning_side_effects=False and counted
                    # nothing. The two were exactly inverted: the number
                    # measured how often a job had rendered the card, not
                    # how often a human had been told the lesson.
                    #
                    # Measured 2026-10-23: 34.5% of 5,313 concept-user
                    # pairs stood at 10 or more, and re-analysing five
                    # games four times in one afternoon added four to every
                    # acknowledgment-bearing card in them. Anything built
                    # on this field -- acknowledgment, mastery, or picking
                    # which lesson to teach next -- was reading that noise.
                    #
                    # Adding the game to the identity of a showing makes it
                    # idempotent: re-rendering a game can never raise the
                    # count again, while a NEW game carrying the same
                    # concept still does. The filter does the work -- when
                    # the game is already recorded nothing matches and
                    # nothing changes -- so it needs no read first and no
                    # transaction.
                    #
                    # The count now means "the number of your games this
                    # lesson has appeared on", which is the coaching
                    # question. True impressions -- did they open the page
                    # and read it -- are a separate thing and still
                    # unrecorded anywhere.
                    # TWO operations, and the split is not cosmetic. One
                    # upsert whose filter contained `shown_games: {$ne:
                    # game_id}` would INSERT A DUPLICATE whenever the game
                    # was already recorded: the existing document fails
                    # that filter, nothing matches, and upsert creates a
                    # second row for the same user and concept.
                    #
                    # So: ensure the row exists on identity alone, then
                    # increment only when this game is new.
                    await db.user_concept_understanding.update_one(
                        {"user_id": user_id, "concept_id": plan.concept_id},
                        {
                            "$set": {
                                "concept_type": plan.concept_type,
                                "concept_text": plan.transferable_learning,
                                "updated_at": datetime.now(timezone.utc).isoformat()
                            },
                            "$setOnInsert": {
                                "user_id": user_id,
                                "concept_id": plan.concept_id,
                                "acknowledged": False,
                                "shown_count": 0,
                                "source_position": fen_before,
                                "created_at": datetime.now(timezone.utc).isoformat()
                            }
                        },
                        upsert=True
                    )
                    if game_id:
                        await db.user_concept_understanding.update_one(
                            {"user_id": user_id,
                             "concept_id": plan.concept_id,
                             "shown_games": {"$ne": game_id}},
                            {"$inc": {"shown_count": 1},
                             "$addToSet": {"shown_games": game_id}},
                        )
                except Exception as e:
                    logger.warning(f"Could not update concept tracking: {e}")
        
        logger.info(f"[DECRYPTION V5] Generated coaching for {len(decryption_data)} moves")
        
        # ─── NARRATIVE ENHANCEMENT PASS ───────────────────────────────
        # Two-stage narrative: try the deterministic PV tactical analyzer
        # first (walks Stockfish's principal variation with python-chess;
        # grounded, no fabrication). If it finds a concrete tactical reason
        # (fork, deflection, material gain), use that as the narrative. If
        # not, the plan's own sentences (generate_concise_narrative, no model
        # since 2026-05-27).
        #
        # Neither stage asks a model, so the pass runs whatever
        # allow_llm_polish says (R155). It used to sit under that flag, so the
        # first analysis (flag on) and every rebuild (flag off) gave the same
        # move a different narrative.
        try:
            from services.pv_tactical_analyzer import explain_best_move_tactically
            from services.v5_llm_narrator import generate_concise_narrative

            mistakes_to_enhance = [
                (i, m) for i, m in enumerate(decryption_data)
                if m.get("severity") in ("mistake", "blunder", "inaccuracy")
                and m.get("plan")
                and m.get("priority") != "silent"
            ]

            if mistakes_to_enhance:
                logger.info(
                    f"[DECRYPTION V5] Enhancing {len(mistakes_to_enhance)} mistakes "
                    f"(deterministic tactical first, plan sentences next)..."
                )

                det_hits = 0
                llm_hits = 0

                for idx, move_data in mistakes_to_enhance:
                    # Stage 1: deterministic PV walk.
                    det_narrative = None
                    try:
                        det_narrative = explain_best_move_tactically(
                            fen_before=move_data.get("fen_before", ""),
                            best_move_uci=move_data.get("best_move_uci", ""),
                            best_move_san=move_data.get("best_move_san", ""),
                            pv_after_best=move_data.get("pv_after_best") or [],
                        )
                    except Exception as e:
                        logger.debug(f"PV analyzer failed for move {idx}: {e}")

                    if det_narrative:
                        decryption_data[idx]["narrative"] = det_narrative
                        decryption_data[idx]["narrative_source"] = "pv_tactical"
                        det_hits += 1
                        continue

                    # Stage 2: the plan's own sentences (no model).
                    try:
                        llm_narrative = await generate_concise_narrative(
                            move_san=move_data.get("move_san", ""),
                            plan_data=move_data.get("plan", {}),
                            phase=move_data.get("phase", "middlegame"),
                            severity=move_data.get("severity", "mistake"),
                            is_user_move=True,
                        )
                        if llm_narrative:
                            decryption_data[idx]["narrative"] = llm_narrative
                            decryption_data[idx]["narrative_source"] = "llm"
                            llm_hits += 1
                    except Exception as e:
                        logger.warning(f"LLM enhancement failed for move {idx}: {e}")

                logger.info(
                    f"[DECRYPTION V5] Narrative pass complete: "
                    f"{det_hits} deterministic, {llm_hits} LLM fallback"
                )
        except ImportError:
            logger.warning("[DECRYPTION V5] Narrative enhancers not available, using rule-based narratives")
        except Exception as e:
            logger.warning(f"[DECRYPTION V5] Narrative enhancement skipped: {e}")

        # Hallucination guard pass — every per-move text the user will
        # see (narrative, consequence, your_plan_now, better_approach)
        # gets verified against that move's FEN. Strings with hallucinated
        # piece references are stripped (set to empty) so the frontend
        # falls back to other available context. Better silence than
        # confidently-wrong claims. Source bugs:
        #   fb_a36d3d477950 ("Your pawn on f4" with no pawn there)
        #   fb_4f5aff6798ed ("Your queen on g5" — actually a bishop)
        #   fb_93b8af5dd608 ("your knight on e5" — knight is enemy's)
        #   fb_274dfae7eb44 ("your bishop on f7" — bishop is enemy's)
        try:
            from services.coaching_text_guard import verify_coaching_text
            stripped = 0
            for item in decryption_data:
                fen = item.get("fen_before") or item.get("fen") or ""
                if not fen:
                    continue
                for field in ("narrative", "consequence", "your_plan_now", "better_approach"):
                    text = (item.get(field) or "").strip()
                    if not text:
                        continue
                    issues = verify_coaching_text(text, fen, user_color=user_color)
                    if issues:
                        logger.warning(
                            f"[DECRYPTION V5] Stripped hallucinated {field} on move "
                            f"{item.get('move_number')} {item.get('move_san')}: "
                            f"{[i.detail for i in issues]}"
                        )
                        item[field] = ""
                        stripped += 1
            if stripped:
                logger.warning(f"[DECRYPTION V5] Hallucination guard stripped {stripped} fields")
        except Exception as e:
            logger.warning(f"[DECRYPTION V5] Hallucination guard skipped: {e}")

        # Vacuous text suppressor — Category 5. After rendering, if the
        # narrative on a mistake/inaccuracy/blunder is vacuous (no
        # squares, no specific moves, no tactical pattern names —
        # filler like "Something just changed on the board"), strip it.
        # Frontend falls back to severity badge + best move, which is
        # honest silence vs. confidently-wrong fluff. Source bugs:
        #   fb_53710952f696, fb_81ea58440719, fb_2d3cd3b7bf57,
        #   fb_50304a538492, fb_2f2b3ec9dcde
        try:
            from services.vacuous_text_detector import strip_vacuous_segments
            vacuous_stripped = 0
            vacuous_partial = 0
            for item in decryption_data:
                severity = (item.get("severity") or "").strip().lower()
                phase = (item.get("phase") or "").strip().lower()
                played_san = item.get("move_san") or ""
                # Sentence-level strip: drops only the filler-bearing
                # sentences, preserving opening names / diagnoses /
                # alt-move recommendations that appear alongside filler.
                # Earlier all-or-nothing wipe nuked captions like
                # "This is the Nimzo Indian Defense… Bishop slides to
                # Bb4. Bishops love open diagonals!" — losing the
                # opening-name content with the praise tail.
                for field in ("narrative", "consequence", "your_plan_now"):
                    text = (item.get(field) or "").strip()
                    if not text:
                        continue
                    cleaned = strip_vacuous_segments(
                        text,
                        severity=severity,
                        played_move_san=played_san,
                        phase=phase,
                    )
                    if cleaned == text:
                        continue  # nothing to do
                    if not cleaned:
                        logger.warning(
                            f"[DECRYPTION V5] Stripped vacuous {field} on move "
                            f"{item.get('move_number')} {played_san}: "
                            f"\"{text[:80]}\""
                        )
                        item[field] = ""
                        vacuous_stripped += 1
                    else:
                        logger.info(
                            f"[DECRYPTION V5] Trimmed filler from {field} on move "
                            f"{item.get('move_number')} {played_san}: "
                            f"\"{text[:80]}\" -> \"{cleaned[:80]}\""
                        )
                        item[field] = cleaned
                        vacuous_partial += 1
            if vacuous_stripped or vacuous_partial:
                logger.warning(
                    f"[DECRYPTION V5] Vacuous-text suppressor: "
                    f"{vacuous_stripped} fields fully stripped, "
                    f"{vacuous_partial} partially trimmed"
                )
        except Exception as e:
            logger.warning(f"[DECRYPTION V5] Vacuous-text suppressor skipped: {e}")

        # Multi-ply chain verifier — Category 8. Coaching strings often
        # claim future move sequences ("After g4 Nxe5 Nxe5, your knight
        # on e5 gets taken"). Verify each move in the chain is legal
        # from the post-played-move position. Illegal chains (typo'd
        # moves, hallucinated sequences) get the field wiped.
        # Source bug: fb_93b8af5dd608 (chain interpretation issues).
        try:
            from services.coaching_text_guard import verify_chain_claims
            chain_stripped = 0
            for item in decryption_data:
                # Compute post-move FEN. The chain claim describes what
                # happens AFTER the played move, so we verify the chain
                # starting from that position.
                fen_pre = item.get("fen_before") or item.get("fen") or ""
                played_san = item.get("move_san") or ""
                if not fen_pre or not played_san:
                    continue
                try:
                    _b = chess.Board(fen_pre)
                    _b.push_san(played_san)
                    fen_post = _b.fen()
                except Exception:
                    continue
                for field in ("narrative", "consequence"):
                    text = (item.get(field) or "").strip()
                    if not text:
                        continue
                    chain_issues = verify_chain_claims(text, fen_post)
                    if chain_issues:
                        logger.warning(
                            f"[DECRYPTION V5] Stripped illegal-chain {field} on move "
                            f"{item.get('move_number')} {played_san}: "
                            f"{[i.detail for i in chain_issues]}"
                        )
                        item[field] = ""
                        chain_stripped += 1
            if chain_stripped:
                logger.warning(f"[DECRYPTION V5] Chain-legality verifier stripped {chain_stripped} fields")
        except Exception as e:
            logger.warning(f"[DECRYPTION V5] Chain-legality verifier skipped: {e}")

        # v72 (2026-05-23) — P2 detector memory: flush the per-user
        # pattern-miss events collected through the loop. Idempotent
        # write (delete-then-insert keyed by user_id+game_id) keeps
        # the corpus correct across regens. Skipped when db is None
        # or game_id wasn't passed; callers without those just lose
        # the per-user log for that run (no functional impact on the
        # caption pipeline).
        # Keeps origin's persist_learning_side_effects guard: a read-only
        # re-render must not write to the event log. Drops origin's
        # `and pattern_miss_events` because the ledger now emits hit and
        # unknown outcomes too, and an empty list is meaningful -- it clears
        # rows left by a previous analysis of this game.
        if (
            persist_learning_side_effects
            and db is not None
            and user_id
            and game_id
        ):
            try:
                from services.pattern_event_logger import replace_events_for_game
                inserted = await replace_events_for_game(
                    db, user_id=user_id, game_id=game_id,
                    events=pattern_miss_events,
                )
                logger.info(
                    f"[pattern_events] flushed {inserted} concept events "
                    f"for user={user_id} game={game_id}"
                )
            except Exception as _flush_exc:
                logger.warning(f"[pattern_events] flush failed: {_flush_exc}")

        if game_teaching_plan_output is not None and game_id:
            try:
                from services.game_review_shadow_runtime import build_shadow_storage_payload
                _shadow_generated_at = datetime.now(timezone.utc)
                game_teaching_plan_output.clear()
                game_teaching_plan_output.update(
                    build_shadow_storage_payload(
                        game_id=game_id,
                        events=tuple(_review_shadow_events),
                        features=_review_shadow_features,
                        generated_at=_shadow_generated_at,
                        source_v5_version=V5_COACHING_VERSION,
                        hidden_opportunity_evaluations=tuple(
                            _review_hidden_opportunity_evaluations
                        ),
                    )
                )
                _candidate_summary = {
                    "schema_version": "candidate_enrichment_summary.v1",
                    "selected": 0,
                    "current": 0,
                    "newly_enriched": 0,
                    "changed": 0,
                    "composed": 0,
                    "unsupported": 0,
                    "rejected": 0,
                    "failed": 0,
                    "stale": 0,
                    "rebuilt": 0,
                }
                for _event_id in (
                    game_teaching_plan_output.get("selected_event_ids") or []
                ):
                    _candidate_context = _candidate_context_by_event_id.get(
                        str(_event_id)
                    )
                    if _candidate_context is None:
                        _candidate_summary["unsupported"] += 1
                        continue
                    _candidate_summary["selected"] += 1
                    _candidate_row = _candidate_context["row"]
                    _candidate_document = _candidate_row.get(
                        "candidate_caption_evidence"
                    )
                    from services.candidate_caption_evidence import (
                        candidate_packet_state,
                    )
                    _candidate_state = candidate_packet_state(
                        _candidate_document,
                        _candidate_row,
                    )
                    if _candidate_state == "current":
                        _candidate_summary["current"] += 1
                    elif candidate_evidence_builder is not None:
                        try:
                            _candidate_packet, _candidate_stats = (
                                candidate_evidence_builder(_candidate_row)
                            )
                            _candidate_document = _candidate_packet.document()
                            _candidate_row["candidate_caption_evidence"] = (
                                _candidate_document
                            )
                            if _candidate_state == "missing":
                                _candidate_summary["newly_enriched"] += 1
                            else:
                                _candidate_summary[_candidate_state] += 1
                                _candidate_summary["rebuilt"] += 1
                        except Exception as _candidate_build_exc:
                            if _candidate_state in {
                                "changed", "rejected", "stale"
                            }:
                                _candidate_summary[_candidate_state] += 1
                            _candidate_summary["failed"] += 1
                            logger.warning(
                                "[candidate-caption] writer failed for %s: %s",
                                _event_id,
                                _candidate_build_exc,
                            )
                            continue
                    elif _candidate_state in {"changed", "rejected", "stale"}:
                        _candidate_summary[_candidate_state] += 1
                    if not _candidate_document:
                        _candidate_summary["unsupported"] += 1
                        continue
                    try:
                        _comparison = _build_candidate_comparison(
                            replace(
                                _candidate_context["inputs"],
                                candidate_caption_evidence=_candidate_document,
                            ),
                            _candidate_context["cause"],
                        )
                    except Exception as _candidate_compose_exc:
                        logger.warning(
                            "[candidate-caption] composition failed for %s: %s",
                            _event_id,
                            _candidate_compose_exc,
                        )
                        _comparison = None
                    if _comparison is None:
                        _candidate_summary["unsupported"] += 1
                        continue
                    _candidate_summary["composed"] += 1
                    # Store the deterministic comparison independently of
                    # rollout. The authenticated route owns exposure and
                    # strips it from legacy or kill-switched responses. This
                    # lets enrichment happen safely before a visible pilot.
                    _output_index = int(
                        _candidate_context["output_index"]
                    )
                    decryption_data[_output_index][
                        "candidate_comparison"
                    ] = _comparison.public_dict()
                game_teaching_plan_output["candidate_enrichment"] = (
                    _candidate_summary
                )
            except Exception as _review_plan_exc:
                logger.warning(
                    "[personalized-review-shadow] planner failed "
                    f"for {game_id}: {_review_plan_exc}"
                )

        return decryption_data
        
    except Exception as e:
        logger.error(f"Error in game decryption V5: {e}")
        import traceback
        traceback.print_exc()
        return []


# ─── SYNC WRAPPER ────────────────────────────────────────────────────

def generate_game_decryption_v5_sync(
    pgn: str,
    user_color: str,
    move_evaluations: List[Dict],
    user_id: str,
    db
) -> List[Dict]:
    """Synchronous wrapper for V5 decryption."""
    try:
        loop = asyncio.new_event_loop()
        result = loop.run_until_complete(
            generate_game_decryption_v5(pgn, user_color, move_evaluations, user_id, db)
        )
        loop.close()
        return result
    except RuntimeError:
        # Already in event loop
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor() as pool:
            future = pool.submit(
                asyncio.run,
                generate_game_decryption_v5(pgn, user_color, move_evaluations, user_id, db)
            )
            return future.result(timeout=180)


# ─── ACKNOWLEDGMENT API ──────────────────────────────────────────────

async def acknowledge_concept(db, user_id: str, concept_id: str) -> bool:
    """
    Mark a concept as acknowledged by the user.
    Called when user clicks "I understand" button.
    """
    try:
        result = await db.user_concept_understanding.update_one(
            {"user_id": user_id, "concept_id": concept_id},
            {
                "$set": {
                    "acknowledged": True,
                    "acknowledged_at": datetime.now(timezone.utc).isoformat(),
                    "updated_at": datetime.now(timezone.utc).isoformat()
                }
            }
        )

        # The click says he has SEEN the idea, nothing more: it no longer adds
        # to coach_memory.learning.concepts_mastered, which the curriculum and
        # Engine 2 read as a learned skill (Mohit, Step 6, 16 Dec).
        return result.modified_count > 0
    except Exception as e:
        logger.error(f"Error acknowledging concept: {e}")
        return False


async def track_concept_application(
    db,
    user_id: str,
    concept_id: str,
    applied_correctly: bool
) -> None:
    """
    Track when user applies (or fails to apply) a concept.
    Called after analyzing a game where the concept was relevant.
    """
    try:
        update_field = "applied_correctly_count" if applied_correctly else "failed_to_apply_count"
        await db.user_concept_understanding.update_one(
            {"user_id": user_id, "concept_id": concept_id},
            {
                "$inc": {update_field: 1},
                "$set": {"updated_at": datetime.now(timezone.utc).isoformat()}
            }
        )
    except Exception as e:
        logger.warning(f"Could not track concept application: {e}")
