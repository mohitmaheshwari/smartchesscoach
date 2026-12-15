"""
Stockfish Chess Engine Service for Chess Coach AI

This module provides accurate chess position evaluation using Stockfish 15,
the world's strongest open-source chess engine.

Features:
- Position evaluation (centipawn scores)
- Best move suggestions
- Move classification (blunder, mistake, inaccuracy, good, excellent)
- Full game analysis with move-by-move evaluation
"""

import chess
import chess.pgn
import chess.engine
import io
import logging
import time
from typing import List, Dict, Any, Optional, Tuple
from dataclasses import dataclass
from enum import Enum

# Import centralized config
from config import STOCKFISH_PATH, STOCKFISH_DEPTH, CP_THRESHOLDS as CONFIG_CP_THRESHOLDS
from config import ANALYSIS_STOCKFISH_PATH, STOCKFISH_PREFETCH_WORKERS

logger = logging.getLogger(__name__)

# Analysis depth - higher = more accurate but slower
DEFAULT_DEPTH = STOCKFISH_DEPTH
QUICK_DEPTH = 12    # For rapid analysis
DEEP_DEPTH = 22     # For critical positions

# The punishment line - what the opponent does after a mistake - is the single
# most-read piece of analysis we produce. The caption's "why" is built from it
# (opp_reply_san) and the review arrows are drawn from it. It was searched at
# depth 12, which is too shallow to pick between close replies that teach
# different lessons: on one hand-checked position the top two replies were
# 14cp apart at depth 12 and 56cp apart at depth 18, and depth 12 preferred the
# one that taught the wrong thing. It runs only on mistakes and turning points,
# a handful per game, so the extra depth is affordable.
PUNISHMENT_DEPTH = 18
# A move that looks like it lost something at the analysis depth is looked at
# again, deeper, before it is called a mistake. Measured on the test copy's
# opponent "mistake" cards (2026-12-14): one search scores the same pair of
# moves 13, 46, 49 and 27 points apart at depths 16-22 in a +5 position, so a
# single depth-18 number cannot tell a 30-point inaccuracy from noise. The
# tester's check of galsanje 23...Nxf1 was depth 22.
CONFIRM_DEPTH = 22
CONFIRM_FROM_CP = 30          # the "inaccuracy" bar (services/severity.py)
# The first words a new student waits for (services/first_moment.py) look only at
# the student's own moves that lost at least first_discovery.MIN_LOSS_CP, and prove
# each one on the board. So in that read only those moves are scored side by side,
# at the analysis depth, and the depth-22 look waits for the full read. Measured
# 2026-12-14 on 5 test games, 4 engines: scoring every move made the first words
# take 92 s against 27 s.
FIRST_WORDS_PAIR_FROM_CP = 100
# The full read: only a move the older arithmetic could call a fault (30 and up,
# by the two-search loss OR by the swing the review falls back on,
# game_decryption_v5_service's derived_loss / opp_cp_loss) is scored side by
# side. Below 30 on both the grade is "good" either way; on the test copy 28% of
# the moves scored side by side were below 30 on both.
SAME_ROOT_FROM_CP = 30
# The depth-22 look runs only where the depth-18 answer sits within this many
# points of a line that changes the grade. Far from a line, the deeper answer
# cannot change what the card says. None: every loss from CONFIRM_FROM_CP up.
CONFIRM_MARGIN_CP: Optional[int] = 10
GRADE_LINES_CP = (30, 50, 100, 250, 400)   # services/severity.py, both sides


def _near_a_line(loss: int) -> bool:
    if loss < CONFIRM_FROM_CP - (CONFIRM_MARGIN_CP or 0):
        return False
    if CONFIRM_MARGIN_CP is None:
        return True
    return any(abs(loss - line) < CONFIRM_MARGIN_CP for line in GRADE_LINES_CP)

# How much of the punishment line we KEEP. The search already produces ~15
# plies at PUNISHMENT_DEPTH; get_principal_variation then slices the list, so
# raising this costs nothing -- no extra engine time, only a few more short
# strings per move.
#
# It was 4, and that window hid the answer on more than half the mistakes we
# could not explain. Measured 2026-09-25 over the freshly regenerated games,
# on the 241 mistakes where no punishment fact fires at ply 1:
#
#     142 (58.9%)  the material actually goes DEEPER in the line
#      99 (41.1%)  genuinely quiet / positional
#
#     ply  3: 51     ply  7: 31     ply 11: 6
#     ply  5: 36     ply  9: 18
#
# Two hand-checked cases: a rook lost to Bxe1 at ply 5, and Qxd3+ at ply 5-6 --
# both computed by the engine and discarded before reaching the database.
PUNISHMENT_PV_PLIES = 12

# How far the best move must beat the second-best before it is "the only
# move". A move that is 30cp better than the alternative is a preference,
# not a necessity, and telling a 900 "this was the only move" when three
# others also held is the kind of overclaim this repo keeps having to undo.
ONLY_MOVE_CP = 150

# Two replies within this are a tie. When that happens the single stored reply
# is an arbitrary pick, and neither the caption nor an arrow should present it
# as "what the opponent does".
REPLY_TIE_CP = 30

# Centipawn thresholds for move classification
# These match Chess.com's classification system
class MoveClassification(str, Enum):
    BRILLIANT = "brilliant"      # Found a very difficult winning move
    GREAT = "great"              # Strong move, better than expected
    BEST = "best"                # The engine's top choice
    EXCELLENT = "excellent"      # Very close to best (< 10 cp loss)
    GOOD = "good"                # Small loss (10-30 cp)
    INACCURACY = "inaccuracy"   # Noticeable loss (30-100 cp)
    MISTAKE = "mistake"          # Significant loss (100-300 cp)
    BLUNDER = "blunder"          # Severe loss (> 300 cp) or missed mate

# Centipawn loss thresholds
CP_THRESHOLDS = {
    "excellent": 10,     # 0-10 cp loss
    "good": 30,          # 10-30 cp loss
    "inaccuracy": 100,   # 30-100 cp loss
    "mistake": 300,      # 100-300 cp loss
    "blunder": float('inf')  # > 300 cp loss
}

# Piece values for sacrifice detection
PIECE_VALUES = {
    chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3,
    chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 0
}

# Minimum eval gap between best and 2nd-best move to qualify as "only good move" (cp)
BRILLIANT_MULTIPV_GAP = 150


@dataclass
class MoveEvaluation:
    """Evaluation result for a single move"""
    move_number: int
    move_san: str           # Standard algebraic notation (e.g., "Nf3")
    move_uci: str           # UCI notation (e.g., "g1f3")
    player: str             # "white" or "black"
    fen_before: str         # FEN position before the move
    eval_before: int        # Centipawn evaluation before the move (from white's perspective)
    eval_after: int         # Centipawn evaluation after the move
    cp_loss: int            # Centipawn loss (always positive, 0 = best move)
    classification: str     # blunder, mistake, inaccuracy, good, excellent, best, brilliant
    best_move_san: str      # What Stockfish recommended
    best_move_uci: str
    is_mate_before: bool    # Was there a forced mate before this move?
    is_mate_after: bool     # Is there a forced mate after this move?
    mate_in_before: Optional[int]  # Mate in X moves (before)
    mate_in_after: Optional[int]   # Mate in X moves (after)
    # Principal variations for understanding WHY moves are good/bad
    # The line from the evaluation search, present on EVERY move including
    # good ones. Separate from pv_after_played, which is the punishment line
    # computed at PUNISHMENT_DEPTH for faulted moves only: keeping them apart
    # means adding this cannot alter a single existing card, and the arrows
    # drawn from pv_after_played stay exactly as they are.
    eval_line_played: List[str] = None
    # What ELSE was playable. The engine reported one best move and never
    # said whether it was the only one or one of four equally good ones --
    # two different lessons, and the second is far more common at 600-1500.
    # Computed on FAULTED moves only: MultiPV costs 3.05x per position
    # (0.881s -> 2.682s measured on disjoint positions, depth 18), and
    # faulted moves are ~19% of a game, so the whole-game cost stays near
    # 1.4x instead of 3x.
    candidates: List[Dict[str, Any]] = None   # [{move_san, eval_cp}], best first
    best_is_only_move: Optional[bool] = None
    pv_after_played: List[str] = None    # What happens after the move you played
    pv_after_best: List[str] = None      # What would happen after the best move
    threat_after_played: str = None      # The immediate threat you face after your move
    # The opponent's top replies WITH evals, so consumers can tell a real
    # punishment from a coin flip between tied moves. See PUNISHMENT_DEPTH.
    opp_replies: List[Dict[str, Any]] = None   # [{move_san, move_uci, eval_cp}], best first
    opp_reply_is_clear: Optional[bool] = None  # top reply beats 2nd by > REPLY_TIE_CP
    # NEW: Position after move and turning point detection
    fen_after: str = None                # FEN position after the move
    is_turning_point: bool = False       # Eval swing >= 120cp
    eval_swing: int = 0                  # Absolute eval change
    is_sacrifice: bool = False           # Material sacrifice detected
    is_brilliant: bool = False           # Brilliant move (sacrifice + only good move)
    # 2026-06-06: opp-move analysis. Previously only USER moves got a
    # detail record; opponent best_move/PV were computed then discarded.
    # Now opponent mistakes/blunders also get a record so the caption
    # layer can explain WHY the opponent's move was bad (what they
    # should have played + the punishment line). This flag lets
    # user-stats computation exclude opponent records.
    is_opponent_move: bool = False
    # How cp_loss was measured. "same_root": the played move and the best
    # move were scored side by side in ONE search of the position before the
    # move (played_vs_best). None: the older way, the best move's score from
    # one search minus the score of a second, separate search of the
    # position after the move -- two trees, so the engine's own move could
    # come out 30-60 points "worse" from search noise alone (galsanje
    # 23...Nxf1, Stockfish's top move, shipped as "a small mistake").
    cp_loss_basis: Optional[str] = None

@dataclass
class GameAnalysis:
    """Complete game analysis result"""
    moves: List[MoveEvaluation]
    blunders: int
    mistakes: int
    inaccuracies: int
    best_moves: int
    excellent_moves: int
    average_cp_loss_white: float
    average_cp_loss_black: float
    accuracy_white: float   # Chess.com style accuracy (0-100)
    accuracy_black: float

class StockfishEngine:
    """Wrapper for Stockfish chess engine"""
    
    def __init__(self, path: str = STOCKFISH_PATH, threads: int = 1, hash_mb: int = 128):
        self.path = path
        self.threads = threads
        self.hash_mb = hash_mb
        self.engine = None
    
    def __enter__(self):
        self.start()
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        self.stop()
    
    def start(self):
        """Start the Stockfish engine"""
        try:
            self.engine = chess.engine.SimpleEngine.popen_uci(self.path)
            self.engine.configure({
                "Threads": self.threads,
                "Hash": self.hash_mb
            })
            logger.info(f"Stockfish engine started: {self.path}")
        except Exception as e:
            logger.error(f"Failed to start Stockfish: {e}")
            raise
    
    def stop(self):
        """Stop the Stockfish engine, and make sure the PROCESS actually dies.

        quit() sends "quit" and waits for a graceful exit. On a wedged engine
        it raises — and because the old version cleared self.engine only AFTER
        the call, the exception propagated with the reference still set and the
        OS process was orphaned. Measured on prod 2026-09-16: five Stockfish
        processes alive between 27 minutes and 2h07 at 0.0% CPU while the
        analysis worker sat idle with an empty queue; earlier the same day one
        had been alive 11 days. They hold memory and they are what made the box
        unusable this morning.

        Clear the reference FIRST so no failure path can leak it, then try a
        graceful quit and fall back to close(), which kills the transport.
        """
        engine, self.engine = self.engine, None
        if engine is None:
            return
        try:
            engine.quit()
        except Exception:
            # Wedged or already dead — take the process down rather than
            # leave it running with nobody holding it.
            try:
                engine.close()
            except Exception:
                logger.warning("Stockfish engine would not close", exc_info=True)
        logger.info("Stockfish engine stopped")
    
    def evaluate_position(self, board: chess.Board, depth: int = DEFAULT_DEPTH) -> Tuple[int, Optional[int]]:
        """
        Evaluate a position.
        
        Returns:
            Tuple of (centipawn_score, mate_in_moves)
            - centipawn_score: Evaluation in centipawns from white's perspective
            - mate_in_moves: If there's a forced mate, number of moves (positive = white mates, negative = black mates)
        """
        if not self.engine:
            raise RuntimeError("Engine not started")
        
        info = self.engine.analyse(board, chess.engine.Limit(depth=depth))
        score = info["score"].white()
        
        if score.is_mate():
            mate_in = score.mate()
            # Convert mate to a large centipawn value for comparison
            cp_value = 10000 - abs(mate_in) * 10  # Closer mate = higher value
            if mate_in < 0:
                cp_value = -cp_value
            return cp_value, mate_in
        else:
            return score.score(), None

    def evaluate_position_with_line(
        self, board: chess.Board, depth: int = DEFAULT_DEPTH,
        pv_length: int = 12,
    ) -> Tuple[int, Optional[int], List[str]]:
        """evaluate_position, without throwing the line away.

        `evaluate_position` calls analyse() and returns only the score; the
        principal variation is in the SAME result dict and is discarded. That
        is why the engine is silent on most of a game.

        Measured 2026-10-22 over 8,831 stored moves: on good moves (cp_loss
        under 50, which are 70% of all moves) 91.8% carry no line at all,
        while eval_after is stored on 100% of them -- so the search ran on
        every one and the line was thrown away each time.

        Mohit: "engine should give us something for everything". This returns
        what the same search already produced, so every move can carry a line
        at no extra engine time.

        Separate method rather than a changed signature: evaluate_position
        has 21 callers and none of them should have to care.
        """
        if not self.engine:
            raise RuntimeError("Engine not started")
        info = self.engine.analyse(board, chess.engine.Limit(depth=depth))
        score = info["score"].white()
        pv_san: List[str] = []
        tb = board.copy()
        for mv in (info.get("pv") or [])[:pv_length]:
            try:
                pv_san.append(tb.san(mv))
                tb.push(mv)
            except Exception:
                break
        if score.is_mate():
            mate_in = score.mate()
            cp_value = 10000 - abs(mate_in) * 10
            if mate_in < 0:
                cp_value = -cp_value
            return cp_value, mate_in, pv_san
        return score.score(), None, pv_san

    def analyse_full(self, board: chess.Board, depth: int = DEFAULT_DEPTH, pv_length: int = 6):
        """ONE analyse → (white-POV centipawns, best_move|None, pv as SAN list).

        Replaces calling evaluate_position + get_best_move + get_principal_variation
        on the SAME position (3 full analyses where 1 suffices). The PWC /evaluate
        latency was re-analysing each position 3x; this collapses it to one. 2026-06-24.
        """
        if not self.engine:
            raise RuntimeError("Engine not started")
        info = self.engine.analyse(board, chess.engine.Limit(depth=depth))
        score = info["score"].white()
        if score.is_mate():
            mate_in = score.mate()
            cp = 10000 - abs(mate_in) * 10
            if mate_in < 0:
                cp = -cp
        else:
            cp = score.score() or 0
        pv = info.get("pv") or []
        best_move = pv[0] if pv else None
        pv_san = []
        tb = board.copy()
        for m in pv[:pv_length]:
            try:
                pv_san.append(tb.san(m))
                tb.push(m)
            except Exception:
                break
        return cp, best_move, pv_san

    def get_best_move(self, board: chess.Board, depth: int = DEFAULT_DEPTH) -> Tuple[chess.Move, int, Optional[int]]:
        """
        Get the best move for a position.
        
        Returns:
            Tuple of (best_move, eval_score, mate_in_moves)
        """
        if not self.engine:
            raise RuntimeError("Engine not started")
        
        result = self.engine.play(board, chess.engine.Limit(depth=depth), info=chess.engine.INFO_SCORE)
        
        # Get evaluation
        if result.info and "score" in result.info:
            score = result.info["score"].white()
            if score.is_mate():
                return result.move, 10000 if score.mate() > 0 else -10000, score.mate()
            return result.move, score.score(), None
        
        return result.move, 0, None
    
    def get_principal_variation(self, board: chess.Board, depth: int = DEFAULT_DEPTH, pv_length: int = 5) -> List[str]:
        """
        Get the principal variation (best line of play) from current position.
        
        Returns:
            List of moves in SAN notation (e.g., ["Bb5+", "Kf7", "Ng5+"])
        """
        if not self.engine:
            raise RuntimeError("Engine not started")
        
        try:
            info = self.engine.analyse(board, chess.engine.Limit(depth=depth))
            pv_moves = info.get("pv", [])
            
            # Convert to SAN notation
            pv_san = []
            temp_board = board.copy()
            for move in pv_moves[:pv_length]:
                pv_san.append(temp_board.san(move))
                temp_board.push(move)
            
            return pv_san
        except Exception as e:
            logger.error(f"Failed to get PV: {e}")
            return []
    
    def played_vs_best(self, board: chess.Board, best: chess.Move, played: chess.Move,
                       depth: int = DEFAULT_DEPTH) -> Optional[Tuple[int, int]]:
        """Score the best move and the played move in ONE search of `board`.

        Returns (best_cp, played_cp), White's point of view, mates as
        10000 - 10*|mate| like evaluate_position. None when the engine does
        not answer for both moves.
        """
        if not self.engine:
            raise RuntimeError("Engine not started")
        try:
            infos = self.engine.analyse(board, chess.engine.Limit(depth=depth),
                                        multipv=2, root_moves=[best, played])
        except Exception as exc:
            logger.debug("[played_vs_best] %s failed: %r", board.fen(), exc)
            return None
        return _pair_scores(infos, best, played)

    def get_top_replies(
        self,
        board: chess.Board,
        num: int = 3,
        depth: int = PUNISHMENT_DEPTH,
    ) -> List[Dict[str, Any]]:
        """The opponent's best replies WITH their evaluations, not just one.

        Why more than one: the caption layer and the review arrows both name
        "what the opponent does next" from a single stored move. When the top
        two replies are close, that single move is an arbitrary pick between
        ideas that teach completely different things.

        Worked example (2026-09-24). After 6.Qd2 in
        1k1r1b1r/... the stored reply was Bxc4 - a bishop trade. The real best
        was h6, a pawn chasing a bishop off g5 so a queen could reach g2. Two
        unrelated lessons. At depth 12 those two moves were 14cp apart (a coin
        flip); at depth 18 they were 56cp apart and h6 was clearly best.

        Returns [{move_san, move_uci, eval_cp}] from the mover's point of view,
        best first. Empty list if the engine cannot answer.
        """
        if not self.engine:
            raise RuntimeError("Engine not started")
        try:
            infos = self.engine.analyse(
                board, chess.engine.Limit(depth=depth), multipv=num)
            if isinstance(infos, dict):
                infos = [infos]
            out: List[Dict[str, Any]] = []
            for info in infos:
                pv = info.get("pv") or []
                if not pv:
                    continue
                score = info.get("score")
                cp = None
                if score is not None:
                    rel = score.relative
                    cp = rel.score(mate_score=100000)
                out.append({
                    "move_san": board.san(pv[0]),
                    "move_uci": pv[0].uci(),
                    "eval_cp": cp,
                })
            return out
        except Exception as e:
            logger.error(f"Failed to get top replies: {e}")
            return []

    def get_candidate_lines(
        self,
        board: chess.Board,
        num: int = 8,
        depth: int = PUNISHMENT_DEPTH,
        pv_length: int = PUNISHMENT_PV_PLIES,
    ) -> List[Dict[str, Any]]:
        """Top `num` moves, each with its FULL continuation.

        get_top_replies() answers the same engine call but keeps only pv[0],
        which is enough to name a move and not enough to explain one. The
        on-demand "Why" button has to play each candidate out before it can
        tell whether that candidate explains itself, so it needs the line.

        Returns [{move_san, move_uci, eval_cp, line_san}] from the mover's
        point of view, best first. `line_san` starts WITH the candidate move.
        Empty list if the engine cannot answer.
        """
        if not self.engine:
            raise RuntimeError("Engine not started")
        try:
            infos = self.engine.analyse(
                board, chess.engine.Limit(depth=depth), multipv=num)
            if isinstance(infos, dict):
                infos = [infos]
            mover = board.turn
            out: List[Dict[str, Any]] = []
            for info in infos:
                pv = info.get("pv") or []
                if not pv:
                    continue
                # SAN has to be generated by walking a board; a detached
                # move list cannot be converted after the fact.
                walker = board.copy(stack=False)
                line_san: List[str] = []
                for mv in pv[:pv_length]:
                    try:
                        line_san.append(walker.san(mv))
                        walker.push(mv)
                    except (ValueError, AssertionError, KeyError):
                        break
                if not line_san:
                    continue
                score = info.get("score")
                cp = None
                if score is not None:
                    cp = score.pov(mover).score(mate_score=100000)
                out.append({
                    "move_san": line_san[0],
                    "move_uci": pv[0].uci(),
                    "eval_cp": cp,
                    "line_san": line_san,
                })
            return out
        except Exception as e:
            logger.error(f"Failed to get candidate lines: {e}")
            return []

    def get_threat(self, board: chess.Board, depth: int = DEFAULT_DEPTH) -> Optional[str]:
        """
        Get the main threat in the position (opponent's best response).

        Returns:
            The threatening move in SAN notation, or None
        """
        if not self.engine:
            raise RuntimeError("Engine not started")
        
        try:
            # Get opponent's best move (which is the threat)
            info = self.engine.analyse(board, chess.engine.Limit(depth=depth))
            pv = info.get("pv", [])
            if pv:
                return board.san(pv[0])
            return None
        except Exception as e:
            logger.error(f"Failed to get threat: {e}")
            return None
    
    def classify_move(
        self,
        cp_loss: int,
        missed_mate: bool = False,
        eval_before_player_cp: Optional[int] = None,
    ) -> str:
        """Classify a move based on centipawn loss.

        Args:
            cp_loss: how much the eval dropped from the moving player's
                perspective. Always >= 0.
            missed_mate: True when the player had a forced mate and
                played a non-mating move. These stay as blunders even
                in winning positions.
            eval_before_player_cp: position eval BEFORE the move, from
                the moving player's perspective. When provided, applies
                winning-/losing-position grace so we don't tag moves as
                blunders just for dropping +900 to +500 (still
                completely winning). Without it, falls back to raw
                cp_loss thresholds.

        The grace mirrors what Chess.com does via win-probability
        deltas: a 400cp drop in a +900 position is meaningless because
        you're still winning by 5 pawns. Calling that a "blunder" in
        the analyzed-game pipeline is the bug that produced 41%
        accuracy on a game Chess.com scored 85%.
        """
        if missed_mate:
            return MoveClassification.BLUNDER

        if cp_loss <= 0:
            return MoveClassification.BEST

        # Position-context grace
        if eval_before_player_cp is not None:
            eval_after_player_cp = eval_before_player_cp - cp_loss

            # Already completely winning AND still completely winning.
            # Worst case is "inaccuracy" — never blunder/mistake.
            if eval_before_player_cp >= 500 and eval_after_player_cp >= 300:
                if cp_loss <= 30:
                    return MoveClassification.EXCELLENT
                elif cp_loss <= 150:
                    return MoveClassification.GOOD
                else:
                    return MoveClassification.INACCURACY

            # Already completely losing AND still completely losing.
            # Don't pile on penalties — the player is fighting a lost
            # game. Worst case "inaccuracy".
            if eval_before_player_cp <= -500 and eval_after_player_cp <= -300:
                if cp_loss <= 100:
                    return MoveClassification.GOOD
                else:
                    return MoveClassification.INACCURACY

            # Dropping FROM winning DOWN to balanced/losing — that's a
            # real blunder (threw the win). Use stricter threshold.
            if eval_before_player_cp >= 500 and eval_after_player_cp < 300:
                # threw a winning position
                if cp_loss >= 200:
                    return MoveClassification.BLUNDER
                elif cp_loss >= 100:
                    return MoveClassification.MISTAKE

        # Standard thresholds (no context, or in roughly balanced
        # positions where every centipawn matters)
        if cp_loss <= CP_THRESHOLDS["excellent"]:
            return MoveClassification.EXCELLENT
        elif cp_loss <= CP_THRESHOLDS["good"]:
            return MoveClassification.GOOD
        elif cp_loss <= CP_THRESHOLDS["inaccuracy"]:
            return MoveClassification.INACCURACY
        elif cp_loss <= CP_THRESHOLDS["mistake"]:
            return MoveClassification.MISTAKE
        else:
            return MoveClassification.BLUNDER

    def is_sacrifice(self, board: chess.Board, move: chess.Move) -> bool:
        """
        Detect if a move is a material sacrifice.

        A sacrifice means giving up more material than you capture.
        Examples: Queen takes pawn, Rook takes pawn, piece for pawn.
        Does NOT count equal exchanges (knight takes knight).
        """
        if not board.is_capture(move):
            return False

        moving_piece = board.piece_at(move.from_square)
        captured_piece = board.piece_at(move.to_square)

        # En passant
        if captured_piece is None and moving_piece and moving_piece.piece_type == chess.PAWN:
            return False

        if not moving_piece or not captured_piece:
            return False

        moving_value = PIECE_VALUES.get(moving_piece.piece_type, 0)
        captured_value = PIECE_VALUES.get(captured_piece.piece_type, 0)

        # Sacrifice = giving up strictly more material (at least 2 points gap)
        return moving_value > captured_value + 1

    def detect_brilliant(self, board: chess.Board, move: chess.Move, depth: int = DEFAULT_DEPTH) -> bool:
        """
        Detect if a move qualifies as brilliant.

        Chess.com criteria (simplified):
        1. The move is a sacrifice (gives up material)
        2. The move is the ONLY good move (all alternatives are significantly worse)
        3. The move is not a simple recapture

        Uses MultiPV analysis to check if alternatives are much worse.
        """
        if not self.engine:
            return False

        # Must be a sacrifice
        if not self.is_sacrifice(board, move):
            return False

        # Skip simple recaptures (if opponent just captured on the same square)
        if board.move_stack:
            last_move = board.move_stack[-1]
            if last_move.to_square == move.to_square:
                return False

        try:
            # MultiPV analysis: get top 3 moves
            infos = self.engine.analyse(
                board,
                chess.engine.Limit(depth=max(depth, 18)),
                multipv=3
            )

            if not infos or len(infos) < 2:
                return False

            # Get eval of best and second-best move
            best_score = infos[0]["score"].white()
            second_score = infos[1]["score"].white()

            # Check that our move IS the best move (or very close)
            best_pv = infos[0].get("pv", [])
            if not best_pv or best_pv[0] != move:
                # Our move isn't the engine's top choice — not brilliant
                # (could still be excellent but not the "only good move")
                return False

            # Calculate gap between best and second-best
            if best_score.is_mate() and not second_score.is_mate():
                # Best move leads to mate but alternative doesn't — brilliant
                return True

            if best_score.is_mate() and second_score.is_mate():
                # Both lead to mate — the sacrifice wasn't necessary
                return False

            if not best_score.is_mate() and not second_score.is_mate():
                gap = best_score.score() - second_score.score()
                # For the side making the move: gap should be large
                if board.turn == chess.BLACK:
                    gap = -gap
                return gap >= BRILLIANT_MULTIPV_GAP

            return False

        except Exception as e:
            logger.debug(f"Brilliant detection failed: {e}")
            return False


# Evaluations are clamped before they are ever subtracted.
#
# Past +/-1000 the game is decided and further "advantage" is not something a
# player can lose: going from winning by ten pawns to winning by twenty is not
# a ten-pawn mistake. evaluate_position also turns a forced mate into a
# sentinel near +/-10000, so without a clamp a lost-either-way position scores
# thousands of centipawns of phantom loss. Measured on real rows before this
# clamp existed: 4064cp reported where the true loss was 1, 3453 where it was
# 8, 4501 where it was 415.
#
# Clamping rather than special-casing mate is deliberate. Mate detection is
# depth-dependent -- the same position gives a mate at depth 18 and an ordinary
# evaluation at depth 20 -- so any rule that branches on "is it mate" inherits
# that instability. A clamp treats both the same way and degrades smoothly.
EVAL_CLAMP_CP = 1000


def _clamp_eval(cp):
    return max(-EVAL_CLAMP_CP, min(EVAL_CLAMP_CP, int(cp)))


def calculate_accuracy(cp_losses: List[int], classifications: List[str] = None) -> float:
    """
    Calculate Chess.com CAPS2-style accuracy score (0-100).
    
    CAPS2 assigns scores based on move classifications, not raw cp loss.
    This produces scores that feel more like "school grades" (50-95 typical).
    
    Move scores (calibrated to match Chess.com CAPS2):
    - Best/Brilliant/Great: 100 points
    - Excellent: 98 points  
    - Good: 90 points
    - Inaccuracy: 65 points
    - Mistake: 35 points
    - Blunder: 0 points
    
    Chess.com also applies smoothing for mate-distance and consecutive blunders,
    which we approximate by being slightly generous on scores.
    """
    if not cp_losses:
        return 100.0
    
    # CAPS2-style move scores (calibrated to Chess.com)
    MOVE_SCORES = {
        "brilliant": 100,
        "great": 100,
        "best": 100,
        "excellent": 98,
        "good": 90,
        "book": 100,  # Opening book moves
        "inaccuracy": 65,
        "mistake": 35,
        "blunder": 0
    }
    
    total_score = 0
    num_moves = len(cp_losses)
    
    # If we have classifications, use them directly
    if classifications and len(classifications) == num_moves:
        prev_was_blunder = False
        for classification in classifications:
            score = MOVE_SCORES.get(classification, 75)  # Default to "good" range
            
            # CAPS2 smoothing: Reduce penalty for consecutive blunders
            if classification == "blunder" and prev_was_blunder:
                score = 15  # Second+ consecutive blunder gets partial credit
            
            total_score += score
            prev_was_blunder = (classification == "blunder")
    else:
        # Fall back to cp_loss-based classification
        for cp_loss in cp_losses:
            abs_loss = abs(cp_loss)
            if abs_loss <= CP_THRESHOLDS["excellent"]:
                total_score += MOVE_SCORES["excellent"]
            elif abs_loss <= CP_THRESHOLDS["good"]:
                total_score += MOVE_SCORES["good"]
            elif abs_loss <= CP_THRESHOLDS["inaccuracy"]:
                total_score += MOVE_SCORES["inaccuracy"]
            elif abs_loss <= CP_THRESHOLDS["mistake"]:
                total_score += MOVE_SCORES["mistake"]
            else:
                total_score += MOVE_SCORES["blunder"]
    
    accuracy = total_score / num_moves
    
    # CAPS2 typically produces scores between 50-95 for normal play
    return round(min(100, max(0, accuracy)), 1)


def _pair_scores(infos, best: chess.Move, played: chess.Move) -> Optional[Tuple[int, int]]:
    """(best_cp, played_cp) White-POV from a root_moves=[best, played] search."""
    if isinstance(infos, dict):
        infos = [infos]
    found = {}
    for info in infos or []:
        pv = info.get("pv") or []
        sc = info.get("score")
        if not pv or sc is None:
            continue
        w = sc.white()
        found[pv[0]] = _mate_cp(w.mate()) if w.is_mate() else w.score()
    if best not in found or played not in found:
        return None
    return found[best], found[played]


def same_root_cp_loss(pair: Optional[Tuple[int, int]], is_white_move: bool) -> Optional[int]:
    """The played move's loss against the best move, both scored in one search."""
    if pair is None:
        return None
    best_cp, played_cp = pair
    if not is_white_move:
        best_cp, played_cp = -best_cp, -played_cp
    return max(0, _clamp_eval(best_cp) - _clamp_eval(played_cp))


def measured_loss(engine, board: chess.Board, best: chess.Move, played: chess.Move,
                  depth: int, confirm: bool = True,
                  seen: Optional[Dict[str, Any]] = None) -> Optional[int]:
    """The played move's loss against the best move, read from ONE search.

    Both moves are scored side by side from `board`, the position before the
    move. A loss at or over the inaccuracy bar is looked at again at
    CONFIRM_DEPTH and the deeper answer stands. None when the engine does not
    answer, and the caller keeps its own number. `seen`, when given, gets the
    scores the answer came from under "pair": (best_cp, played_cp), White's
    side, mates as _mate_cp.
    """
    white = board.turn == chess.WHITE
    pair = engine.played_vs_best(board, best, played, depth)
    loss = same_root_cp_loss(pair, white)
    if confirm and loss is not None and _near_a_line(loss) and depth < CONFIRM_DEPTH:
        deeper_pair = engine.played_vs_best(board, best, played, CONFIRM_DEPTH)
        deeper = same_root_cp_loss(deeper_pair, white)
        if deeper is not None:
            loss, pair = deeper, deeper_pair
    if seen is not None and loss is not None:
        seen["pair"] = pair
    return loss


# A score at or beyond this is a mate (_mate_cp writes 10000 - 10 * moves).
PAIR_MATE_CP = 9000


def mate_the_pair_saw(pair: Optional[Tuple[int, int]], mover_is_white: bool) -> Optional[int]:
    """A forced mate against the mover that the side-by-side search found
    after the PLAYED move and not after the best one: the mate, White-relative
    and signed like mate_info (negative = Black mates). None otherwise.

    Mate is found at some depths and not at others (5a26ab68 17.Be3, mate in
    8: one depth-18 search of the position after the move saw it, another did
    not, and the card read "inaccuracy"). When the search that scored the two
    moves side by side sees it, the row says so, and the review's own
    walked-into-mate rule grades it (services/severity.classify_severity).
    """
    if pair is None:
        return None
    best_cp, played_cp = pair
    sign = 1 if mover_is_white else -1
    if sign * played_cp > -PAIR_MATE_CP or sign * best_cp <= -PAIR_MATE_CP:
        return None
    moves = max(1, (10000 - abs(int(played_cp))) // 10)
    return moves if played_cp > 0 else -moves


def _mate_cp(mate_in: int) -> int:
    cp_value = 10000 - abs(mate_in) * 10
    return -cp_value if mate_in < 0 else cp_value


class _PrefetchedEngine:
    """Answers the per-move loop's searches from a table filled in parallel.

    The loop searches the same position twice in a row (best move before the
    move, eval + line after the previous one), and for a faulted move runs up
    to five more searches one after another. _prefetch_positions does them up
    front, split over several engine processes, keyed by (fen, depth, multipv).
    Anything not in the table goes to the real engine exactly as before, so a
    miss costs time, never correctness.

    Each method returns what the StockfishEngine method of the same name
    returns, including its own mate convention: get_best_move uses +-10000,
    the evaluate_* methods use 10000 - 10*|mate|.
    """

    def __init__(self, engine: "StockfishEngine", table: Dict[tuple, Any]):
        self._engine = engine
        self._table = table
        self.hits = 0
        self.misses = 0

    def __getattr__(self, name):
        return getattr(self._engine, name)

    def _get(self, board: chess.Board, depth: int, multipv: int = 1):
        value = self._table.get((board.fen(), depth, multipv))
        if value is None:
            self.misses += 1
        else:
            self.hits += 1
        return value

    def evaluate_position(self, board: chess.Board, depth: int = DEFAULT_DEPTH):
        info = self._get(board, depth)
        if info is None:
            return self._engine.evaluate_position(board, depth)
        score = info["score"].white()
        if score.is_mate():
            return _mate_cp(score.mate()), score.mate()
        return score.score(), None

    def evaluate_position_with_line(self, board: chess.Board, depth: int = DEFAULT_DEPTH, pv_length: int = 12):
        info = self._get(board, depth)
        if info is None:
            return self._engine.evaluate_position_with_line(board, depth, pv_length)
        score = info["score"].white()
        pv_san: List[str] = []
        tb = board.copy()
        for mv in (info.get("pv") or [])[:pv_length]:
            try:
                pv_san.append(tb.san(mv))
                tb.push(mv)
            except Exception:
                break
        if score.is_mate():
            return _mate_cp(score.mate()), score.mate(), pv_san
        return score.score(), None, pv_san

    def get_best_move(self, board: chess.Board, depth: int = DEFAULT_DEPTH):
        info = self._get(board, depth)
        pv = (info or {}).get("pv") or []
        if info is None or not pv:
            return self._engine.get_best_move(board, depth)
        score = info["score"].white()
        if score.is_mate():
            return pv[0], 10000 if score.mate() > 0 else -10000, score.mate()
        return pv[0], score.score(), None

    def played_vs_best(self, board: chess.Board, best: chess.Move, played: chess.Move,
                       depth: int = DEFAULT_DEPTH):
        key = (board.fen(), depth, 2, (best.uci(), played.uci()))
        infos = self._table.get(key)
        if infos is None:
            self.misses += 1
            return self._engine.played_vs_best(board, best, played, depth)
        self.hits += 1
        return _pair_scores(infos, best, played)

    def get_principal_variation(self, board: chess.Board, depth: int = DEFAULT_DEPTH, pv_length: int = 5):
        info = self._get(board, depth)
        if info is None:
            return self._engine.get_principal_variation(board, depth, pv_length)
        try:
            pv_san = []
            temp_board = board.copy()
            for move in (info.get("pv") or [])[:pv_length]:
                pv_san.append(temp_board.san(move))
                temp_board.push(move)
            return pv_san
        except Exception as e:
            logger.error(f"Failed to get PV: {e}")
            return []

    def get_threat(self, board: chess.Board, depth: int = DEFAULT_DEPTH):
        info = self._get(board, depth)
        if info is None:
            return self._engine.get_threat(board, depth)
        try:
            pv = info.get("pv") or []
            return board.san(pv[0]) if pv else None
        except Exception as e:
            logger.error(f"Failed to get threat: {e}")
            return None

    def get_top_replies(self, board: chess.Board, num: int = 3, depth: int = PUNISHMENT_DEPTH):
        infos = self._get(board, depth, num)
        if infos is None:
            return self._engine.get_top_replies(board, num, depth)
        try:
            out: List[Dict[str, Any]] = []
            for info in infos:
                pv = info.get("pv") or []
                if not pv:
                    continue
                score = info.get("score")
                cp = score.relative.score(mate_score=100000) if score is not None else None
                out.append({"move_san": board.san(pv[0]), "move_uci": pv[0].uci(), "eval_cp": cp})
            return out
        except Exception as e:
            logger.error(f"Failed to get top replies: {e}")
            return []

    def get_candidate_lines(self, board: chess.Board, num: int = 8, depth: int = PUNISHMENT_DEPTH,
                            pv_length: int = PUNISHMENT_PV_PLIES):
        infos = self._get(board, depth, num)
        if infos is None:
            return self._engine.get_candidate_lines(board, num, depth, pv_length)
        try:
            mover = board.turn
            out: List[Dict[str, Any]] = []
            for info in infos:
                pv = info.get("pv") or []
                if not pv:
                    continue
                walker = board.copy(stack=False)
                line_san: List[str] = []
                for mv in pv[:pv_length]:
                    try:
                        line_san.append(walker.san(mv))
                        walker.push(mv)
                    except (ValueError, AssertionError, KeyError):
                        break
                if not line_san:
                    continue
                score = info.get("score")
                cp = score.pov(mover).score(mate_score=100000) if score is not None else None
                out.append({"move_san": line_san[0], "move_uci": pv[0].uci(), "eval_cp": cp,
                            "line_san": line_san})
            return out
        except Exception as e:
            logger.error(f"Failed to get candidate lines: {e}")
            return []


def _run_searches(jobs: List[tuple], workers: int, path: str) -> Dict[tuple, Any]:
    """Run (fen, depth, multipv) searches over `workers` engine processes.

    Contiguous slices keep consecutive positions on one engine, as the single
    engine had them. A search that fails is left out of the table.
    """
    from concurrent.futures import ThreadPoolExecutor

    jobs = list(dict.fromkeys(jobs))
    if not jobs:
        return {}
    size = max(1, -(-len(jobs) // workers))
    slices = [jobs[i:i + size] for i in range(0, len(jobs), size)]

    def run(chunk):
        out = {}
        eng = StockfishEngine(path=path)
        try:
            eng.start()
            for job in chunk:
                fen, d, mpv = job[:3]
                try:
                    board = chess.Board(fen)
                    if len(job) > 3:
                        # (fen, depth, 2, (best_uci, played_uci)): both moves
                        # scored in one search -- see played_vs_best.
                        roots = [chess.Move.from_uci(u) for u in job[3]]
                        infos = eng.engine.analyse(board, chess.engine.Limit(depth=d),
                                                   multipv=len(roots), root_moves=roots)
                        if isinstance(infos, dict):
                            infos = [infos]
                        out[job] = [{"score": i.get("score"), "pv": list(i.get("pv") or [])}
                                    for i in infos]
                    elif mpv == 1:
                        info = eng.engine.analyse(board, chess.engine.Limit(depth=d))
                        if "score" in info:
                            out[(fen, d, 1)] = {"score": info["score"], "pv": list(info.get("pv") or [])}
                    else:
                        infos = eng.engine.analyse(board, chess.engine.Limit(depth=d), multipv=mpv)
                        if isinstance(infos, dict):
                            infos = [infos]
                        out[(fen, d, mpv)] = [{"score": i.get("score"), "pv": list(i.get("pv") or [])}
                                              for i in infos]
                except Exception as exc:
                    logger.debug("[prefetch] %s d%s m%s failed: %r", fen, d, mpv, exc)
        finally:
            eng.stop()
        return out

    table: Dict[tuple, Any] = {}
    with ThreadPoolExecutor(max_workers=len(slices)) as pool:
        for part in pool.map(run, slices):
            table.update(part)
    return table


def _prefetch_positions(game, depth: int, workers: int, path: str, user_color: str,
                        seed: Optional[Dict[tuple, Any]] = None,
                        same_root: str = "all") -> Dict[tuple, Any]:
    """Pass 1: every position of the game once. Pass 2: the extra searches the
    loop runs for the player's costly moves and big swings, judged from pass 1
    with the loop's own arithmetic. A superset is harmless (unused entries are
    never read); a move pass 2 skipped simply asks the real engine.

    `seed` is searches somebody already paid for -- the opening window read
    first for a new student (services/first_moment.py). The same position at
    the same depth has the same answer, so it is never searched twice. It is
    filled in place, so after the call the caller's own dict holds everything
    this run searched; nothing engine-shaped is ever put in the result, which
    gets stored."""
    board = game.board()
    plies = []
    for node in game.mainline():
        before = board.fen()
        is_white = board.turn == chess.WHITE
        board.push(node.move)
        plies.append((before, board.fen(), node.move, is_white, board.is_checkmate()))
    positions = [game.board().fen()] + [after for _, after, _, _, _ in plies]
    table: Dict[tuple, Any] = seed if seed is not None else {}
    table.update(_run_searches(
        [j for j in ((f, depth, 1) for f in positions) if j not in table], workers, path))

    def white_eval(fen, best_convention):
        info = table.get((fen, depth, 1))
        if info is None:
            return None
        sc = info["score"].white()
        if sc.is_mate():
            return (10000 if sc.mate() > 0 else -10000) if best_convention else _mate_cp(sc.mate())
        return sc.score()

    def two_search_loss(before, after, move, is_white):
        """The older numbers for a move: the best move's score minus the score
        after the move, or the swing from the position before (what the review
        falls back on), whichever is larger. Pass 3 replaces them where measured."""
        info = table.get((before, depth, 1))
        best_eval, cur, prev = white_eval(before, True), white_eval(after, False), white_eval(before, False)
        if info is None or best_eval is None or cur is None or prev is None or not info.get("pv"):
            return 0
        sign = 1 if is_white else -1
        return max(0, _clamp_eval(sign * best_eval) - _clamp_eval(sign * cur),
                   _clamp_eval(sign * prev) - _clamp_eval(sign * cur))

    extra = []
    for before, after, move, is_white, mate in plies:
        info = table.get((before, depth, 1))
        if info and info.get("pv") and info["pv"][0] != move and not mate and (
                (same_root == "all" and two_search_loss(before, after, move, is_white) >= SAME_ROOT_FROM_CP)
                or ((user_color == "white") == is_white
                    and two_search_loss(before, after, move, is_white) >= FIRST_WORDS_PAIR_FROM_CP)):
            extra.append((before, depth, 2, (info["pv"][0].uci(), move.uci())))
        if (user_color == "white") != is_white:
            continue
        info = table.get((before, depth, 1))
        best_eval, cur, prev = white_eval(before, True), white_eval(after, False), white_eval(before, False)
        if info is None or best_eval is None or cur is None or prev is None or not info.get("pv"):
            continue
        best = info["pv"][0]
        cp_loss = 0
        if best != move and not mate:
            bm = best_eval if is_white else -best_eval
            am = cur if is_white else -cur
            cp_loss = max(0, _clamp_eval(bm) - _clamp_eval(am))
        if cp_loss > CP_THRESHOLDS["excellent"] or abs(cur - prev) >= 120:
            bb = chess.Board(before)
            if bb.is_legal(best):
                bb.push(best)
                extra.append((bb.fen(), PUNISHMENT_DEPTH, 1))
            extra += [(before, PUNISHMENT_DEPTH, 3), (after, PUNISHMENT_DEPTH, 3), (after, PUNISHMENT_DEPTH, 1)]
    table.update(_run_searches([j for j in extra if j not in table], workers, path))

    confirm = []
    if depth < CONFIRM_DEPTH and same_root == "all":
        for job in extra:
            if len(job) < 4 or job not in table:
                continue
            fen, _d, _m, (best_uci, played_uci) = job
            b = chess.Board(fen)
            loss = same_root_cp_loss(
                _pair_scores(table[job], chess.Move.from_uci(best_uci), chess.Move.from_uci(played_uci)),
                b.turn == chess.WHITE)
            if loss is not None and _near_a_line(loss):
                confirm.append((fen, CONFIRM_DEPTH, 2, (best_uci, played_uci)))
    table.update(_run_searches([j for j in confirm if j not in table], workers, path))
    return table


def analyze_game_with_stockfish(pgn_string: str, user_color: str = "white", depth: int = DEFAULT_DEPTH,
                                prefetch_workers: Optional[int] = None,
                                seed_table: Optional[Dict[tuple, Any]] = None,
                                same_root: str = "all") -> Dict[str, Any]:
    # seed_table: searches already paid for, filled in place with everything
    # this run adds. Pass the same dict to a later run of the same game and no
    # position is searched twice (services/first_moment.py).
    # same_root: "all" scores every non-best move side by side with the best
    # move (and looks again at depth 22 from the inaccuracy bar). "first_words":
    # only the player's own moves the first words can show
    # (FIRST_WORDS_PAIR_FROM_CP and up), at this depth only.
    """
    Analyze a complete game using Stockfish.
    
    Args:
        pgn_string: The game in PGN format
        user_color: Which color the user played ("white" or "black")
        depth: Analysis depth (higher = more accurate but slower)
    
    Returns:
        Complete analysis with move-by-move evaluations
    """
    try:
        # Parse PGN
        pgn_io = io.StringIO(pgn_string)
        game = chess.pgn.read_game(pgn_io)
        
        if not game:
            logger.error("Failed to parse PGN")
            return {"error": "Failed to parse PGN"}
        
        moves_analysis = []
        # 2026-06-06: opponent mistake/blunder detail records kept in a
        # SEPARATE list so the widely-consumed user-only `moves` structure
        # (cognitive-gap extraction, puzzle extraction, positional prev-eval
        # indexing) stays untouched. The V5 caption layer merges this into
        # its FEN-keyed eval_lookup so opp moves can carry best_move + PV.
        opponent_analysis = []
        white_cp_losses = []
        black_cp_losses = []
        white_classifications = []  # Track classifications for CAPS2-style accuracy
        black_classifications = []
        
        blunders = 0
        mistakes = 0
        inaccuracies = 0
        best_moves = 0
        excellent_moves = 0
        
        workers = STOCKFISH_PREFETCH_WORKERS if prefetch_workers is None else max(1, int(prefetch_workers))
        prefetch_seconds = 0.0
        with StockfishEngine(path=ANALYSIS_STOCKFISH_PATH) as engine:
            if workers > 1:
                _t0 = time.perf_counter()
                engine = _PrefetchedEngine(
                    engine, _prefetch_positions(game, depth, workers, ANALYSIS_STOCKFISH_PATH,
                                                user_color, seed_table, same_root))
                prefetch_seconds = time.perf_counter() - _t0
                logger.info("[prefetch] %d searches in %.1fs with %d engines (%s)",
                            len(engine._table), prefetch_seconds, workers,
                            ANALYSIS_STOCKFISH_PATH)
            board = game.board()
            prev_eval = 0
            prev_mate = None
            
            # Get initial evaluation
            prev_eval, prev_mate = engine.evaluate_position(board, depth)
            
            move_number = 0
            for node in game.mainline():
                move = node.move
                move_number += 1
                
                is_white_move = board.turn == chess.WHITE
                player = "white" if is_white_move else "black"
                
                # Get best move before making the actual move
                best_move, best_eval, best_mate = engine.get_best_move(board, depth)
                best_move_san = board.san(best_move)
                
                # Make the actual move
                move_san = board.san(move)
                board_before_move = board.copy(stack=False)
                board.push(move)
                
                # Check if the game is over (checkmate, stalemate, etc.)
                is_checkmate = board.is_checkmate()
                
                # Evaluate position after the move.
                #
                # The same search produces the line; keeping it is what lets
                # EVERY move carry one, not only the faulted ones. Stored
                # under its own key (`eval_line_played`) so that nothing
                # reading `pv_after_played` -- the arrow builder above all --
                # sees any change on any existing card.
                current_eval, current_mate, eval_line_played = (
                    engine.evaluate_position_with_line(board, depth))
                # The next move starts from what this search saw. A mate
                # written onto THIS row from the side-by-side search below is
                # not carried on: the opponent is never marked for "missing"
                # a mate their own search did not see.
                next_from = (current_eval, current_mate)
                
                # Centipawn loss, measured against the BEST move and with both
                # evaluations clamped first. best_eval was previously computed
                # and then never used: the loss was taken against the position's
                # standing eval, which drifts.
                best_for_mover = best_eval if is_white_move else -best_eval
                after_for_mover = current_eval if is_white_move else -current_eval

                cp_loss_basis = None
                if move == best_move or is_checkmate:
                    cp_loss = 0
                    cp_loss_basis = "same_root"   # exact: nothing better to compare
                else:
                    cp_loss = max(
                        0,
                        _clamp_eval(best_for_mover) - _clamp_eval(after_for_mover),
                    )
                    # The two numbers above come from two different searches
                    # (the position before, the position after), so their
                    # difference carries both searches' noise. Score the two
                    # moves side by side from the SAME position instead.
                    mover_is_user = (user_color == "white") == is_white_move
                    _measured = None
                    _sign = 1 if is_white_move else -1
                    _older = max(cp_loss, _clamp_eval(_sign * prev_eval) - _clamp_eval(_sign * current_eval))
                    _seen: Dict[str, Any] = {}
                    if ((same_root == "all" and _older >= SAME_ROOT_FROM_CP)
                            or (mover_is_user and _older >= FIRST_WORDS_PAIR_FROM_CP)):
                        _measured = measured_loss(engine, board_before_move, best_move, move, depth,
                                                  confirm=same_root == "all", seen=_seen)
                    if _measured is not None:
                        cp_loss, cp_loss_basis = _measured, "same_root"
                    # A mate after the played move that the search of the
                    # position after it missed, and the best move avoids.
                    _pair_mate = mate_the_pair_saw(_seen.get("pair"), is_white_move)
                    if _pair_mate is not None and _sign * current_eval > -PAIR_MATE_CP:
                        current_eval, current_mate = _mate_cp(_pair_mate), _pair_mate

                if cp_loss > 0:
                    if is_white_move:
                        white_cp_losses.append(cp_loss)
                    else:
                        black_cp_losses.append(cp_loss)

                # Check for missed mate - but NOT if the player just delivered mate
                missed_mate = False
                if not is_checkmate:
                    missed_mate = prev_mate is not None and (
                        (is_white_move and prev_mate > 0 and (current_mate is None or current_mate <= 0)) or
                        (not is_white_move and prev_mate < 0 and (current_mate is None or current_mate >= 0))
                    )
                
                # Classify the move with position context.
                # Convert prev_eval (white's POV) to moving player's POV
                # so the classifier can apply winning-position grace.
                eval_before_player = prev_eval if is_white_move else -prev_eval
                classification = engine.classify_move(
                    cp_loss, missed_mate, eval_before_player_cp=eval_before_player,
                )

                # Detect sacrifice and brilliant moves
                move_is_sacrifice = False
                move_is_brilliant = False
                if classification in (MoveClassification.BEST, MoveClassification.EXCELLENT):
                    # Only check user's moves for brilliant (saves analysis time)
                    is_user_move = (user_color == "white" and is_white_move) or (user_color == "black" and not is_white_move)
                    if is_user_move:
                        board.pop()  # undo to check position before move
                        move_is_sacrifice = engine.is_sacrifice(board, move)
                        if move_is_sacrifice:
                            move_is_brilliant = engine.detect_brilliant(board, move, depth)
                            if move_is_brilliant:
                                classification = MoveClassification.BRILLIANT
                        board.push(move)  # redo

                # Track classifications for CAPS2-style accuracy
                classification_str = classification.value if hasattr(classification, 'value') else str(classification)
                if is_white_move:
                    white_classifications.append(classification_str)
                else:
                    black_classifications.append(classification_str)

                # Count classifications
                if classification == MoveClassification.BRILLIANT:
                    best_moves += 1  # brilliant counts as best for stats
                elif classification == MoveClassification.BLUNDER:
                    blunders += 1
                elif classification == MoveClassification.MISTAKE:
                    mistakes += 1
                elif classification == MoveClassification.INACCURACY:
                    inaccuracies += 1
                elif classification == MoveClassification.BEST:
                    best_moves += 1
                elif classification == MoveClassification.EXCELLENT:
                    excellent_moves += 1
                
                # Only include analysis for the user's moves
                if (user_color == "white" and is_white_move) or (user_color == "black" and not is_white_move):
                    # Get FEN before this move (need to undo and redo)
                    board.pop()
                    fen_before = board.fen()
                    
                    # For mistakes/inaccuracies/blunders, get PV lines to explain WHY
                    pv_after_played = []
                    pv_after_best = []
                    threat_after_played = None
                    opp_replies = []
                    opp_reply_is_clear = None
                    candidates = []
                    best_is_only_move = None

                    is_bad_move = classification in [MoveClassification.INACCURACY, MoveClassification.MISTAKE, MoveClassification.BLUNDER]

                    if is_bad_move:
                        # Get PV after the best move (what SHOULD have happened)
                        best_board = board.copy()
                        best_board.push(best_move)
                        pv_after_best = engine.get_principal_variation(best_board, depth=PUNISHMENT_DEPTH, pv_length=PUNISHMENT_PV_PLIES)

                        # Get PV after the played move (shows the PROBLEM)
                        played_board = board.copy()
                        played_board.push(move)
                        pv_after_played = engine.get_principal_variation(played_board, depth=PUNISHMENT_DEPTH, pv_length=PUNISHMENT_PV_PLIES)

                        # Get the immediate threat after the played move
                        threat_after_played = engine.get_threat(played_board, depth=PUNISHMENT_DEPTH)

                        # The opponent's top replies WITH evals, so a reader can
                        # tell "this is THE punishment" from "these are tied and
                        # we are picking one". Captions and arrows both name the
                        # opponent's reply; neither should sound certain about a
                        # coin flip.
                        # What else was playable, from the position BEFORE
                        # the move. ONLY_MOVE_CP is the margin that makes the
                        # best move genuinely the only one worth playing.
                        try:
                            _cands = engine.get_candidate_lines(
                                board, num=3, depth=PUNISHMENT_DEPTH,
                                pv_length=1)
                            candidates = [
                                {"move_san": c.get("move_san"),
                                 "eval_cp": c.get("eval_cp")}
                                for c in _cands][:3]
                            if len(candidates) >= 2:
                                _c0 = candidates[0].get("eval_cp")
                                _c1 = candidates[1].get("eval_cp")
                                if _c0 is not None and _c1 is not None:
                                    best_is_only_move = (_c0 - _c1) >= ONLY_MOVE_CP
                            elif len(candidates) == 1:
                                best_is_only_move = True
                        except Exception:
                            candidates, best_is_only_move = [], None

                        opp_replies = engine.get_top_replies(
                            played_board, num=3, depth=PUNISHMENT_DEPTH)
                        if len(opp_replies) >= 2:
                            a, b = opp_replies[0].get("eval_cp"), opp_replies[1].get("eval_cp")
                            if a is not None and b is not None:
                                opp_reply_is_clear = abs(a - b) > REPLY_TIE_CP
                        elif len(opp_replies) == 1:
                            opp_reply_is_clear = True  # only one legal-ish answer

                    # A move can be fine and still not be the best one, and on
                    # those cards the BETTER move is the whole lesson. The
                    # block above runs only for inaccuracy/mistake/blunder, so
                    # a good move with a better alternative kept no line at
                    # all. Mohit found the case: 1.e4 e5 2.Nf3 Nc6 3.Bc4 Nf6
                    # 4.Nc3 Bc5, where Nxe4 is the fork trick -- give the
                    # knight, play d5 forking bishop and knight, win it back.
                    # Stored at 27cp, severity "good", pv_after_best = [], so
                    # the caption fell back to "it moves into the middle,
                    # where it takes squares away from their pieces" and the
                    # tactic was never nameable. Material dips to -2 and
                    # returns to 0 by ply 6, which no detector can see without
                    # the line.
                    #
                    # ONE call, not the five above: the played move was not
                    # bad, so there is no punishment to explain, no threat and
                    # no tie among opponent replies. Measured over 60 games,
                    # this adds a mean of 4.6 positions per game at 0.97s each
                    # -- about 3% of the ~130s Stockfish pass -- because most
                    # sub-threshold moves ARE best and 10.4 lines a game are
                    # already stored.
                    #
                    # Same bar the stored `is_best` flag uses, so "not best"
                    # means exactly what the rest of the pipeline means by it.
                    if (not pv_after_best
                            and best_move is not None
                            and cp_loss > CP_THRESHOLDS["excellent"]):
                        try:
                            _better = board.copy()
                            _better.push(best_move)
                            pv_after_best = engine.get_principal_variation(
                                _better, depth=PUNISHMENT_DEPTH,
                                pv_length=PUNISHMENT_PV_PLIES)
                        except Exception as _pv_exc:
                            logger.debug(
                                "[pv_after_best] non-best line unavailable "
                                "at move %s: %r", move_number, _pv_exc)

                    board.push(move)
                    fen_after = board.fen()  # Store position after move
                    
                    # Detect turning point (eval swing >= 120 cp)
                    eval_swing = abs(current_eval - prev_eval)
                    is_turning_point = eval_swing >= 120 and not is_bad_move
                    
                    # If turning point but not already computed PV, compute now
                    if is_turning_point and not pv_after_played:
                        board.pop()
                        # Get PV after best move
                        best_board = board.copy()
                        best_board.push(best_move)
                        pv_after_best = engine.get_principal_variation(best_board, depth=PUNISHMENT_DEPTH, pv_length=PUNISHMENT_PV_PLIES)
                        
                        # Get PV after played move
                        played_board = board.copy()
                        played_board.push(move)
                        pv_after_played = engine.get_principal_variation(played_board, depth=PUNISHMENT_DEPTH, pv_length=PUNISHMENT_PV_PLIES)
                        opp_replies = engine.get_top_replies(
                            played_board, num=3, depth=PUNISHMENT_DEPTH)
                        if len(opp_replies) >= 2:
                            _a, _b = opp_replies[0].get("eval_cp"), opp_replies[1].get("eval_cp")
                            if _a is not None and _b is not None:
                                opp_reply_is_clear = abs(_a - _b) > REPLY_TIE_CP
                        
                        board.push(move)
                    
                    move_eval = MoveEvaluation(
                        move_number=(move_number + 1) // 2,
                        move_san=move_san,
                        move_uci=move.uci(),
                        player=player,
                        fen_before=fen_before,
                        eval_before=prev_eval,
                        eval_after=current_eval,
                        cp_loss=cp_loss,
                        cp_loss_basis=cp_loss_basis,
                        classification=classification,
                        best_move_san=best_move_san if best_move != move else move_san,
                        best_move_uci=best_move.uci() if best_move != move else move.uci(),
                        is_mate_before=prev_mate is not None,
                        is_mate_after=current_mate is not None,
                        mate_in_before=prev_mate,
                        mate_in_after=current_mate,
                        pv_after_played=pv_after_played,
                        eval_line_played=eval_line_played,
                        candidates=candidates,
                        best_is_only_move=best_is_only_move,
                        opp_replies=opp_replies,
                        opp_reply_is_clear=opp_reply_is_clear,
                        pv_after_best=pv_after_best,
                        threat_after_played=threat_after_played,
                        fen_after=fen_after,
                        is_turning_point=is_turning_point,
                        eval_swing=eval_swing,
                        is_sacrifice=move_is_sacrifice,
                        is_brilliant=move_is_brilliant
                    )
                    moves_analysis.append(move_eval)

                # 2026-06-06 — OPPONENT-MOVE DETAIL for opp mistakes/blunders.
                # Mirror of the user-move record above, gated on the move being
                # the opponent's AND classified as an error. The engine already
                # computed best_move (line ~530) + the eval; previously that was
                # discarded for opponent moves. Storing it lets the caption layer
                # explain WHY the opponent's move was bad (missed capture, missed
                # mate, traded active pieces for inactive, etc.). Cost is bounded:
                # only opp errors get the PV treatment, same gate as user PV.
                else:
                    _opp_is_error = classification in (
                        MoveClassification.INACCURACY,
                        MoveClassification.MISTAKE,
                        MoveClassification.BLUNDER,
                    )
                    # EVERY opponent move is stored, the same as the user's.
                    #
                    # This used to be `if _opp_is_error`, so only their
                    # mistakes survived. Measured 2026-10-23 over 200 games:
                    # 5,264 of the user's moves played and 5,719 stored,
                    # against 5,261 of the opponent's played and **499
                    # stored** -- 9.5%. 23.8 opponent moves a game were
                    # thrown away before anything could look at them.
                    #
                    # Mohit, on the a4 card that prompted this: "we need to
                    # keep every opponent moves too, like we keep user
                    # moves, that's really really required." He is right,
                    # and the card he was reading proves it: a4 prepares b4
                    # against the bishop on c5, the shape detector finds it
                    # on that exact position, and it could never fire in
                    # production because a4 is a GOOD move and good
                    # opponent moves did not exist in the data.
                    #
                    # The ENGINE cost does not change. The punishment lines
                    # below are still computed only for errors, which is
                    # where the two extra searches per move live. A quiet
                    # opponent move stores what has already been computed
                    # for it: the position, the move, the eval, the loss,
                    # and the floor line.
                    if True:
                        # board currently has the played move pushed (line ~535).
                        board.pop()  # undo to reach the pre-move (opp-to-move) position
                        opp_fen_before = board.fen()
                        # best_move / best_move_san were computed above (lines
                        # ~530-531) for THIS pre-move position — reuse them.
                        opp_pv_after_played: List[str] = []
                        opp_pv_after_best: List[str] = []
                        if _opp_is_error and best_move != move:
                            _bb = board.copy()
                            _bb.push(best_move)
                            opp_pv_after_best = engine.get_principal_variation(_bb, depth=12, pv_length=PUNISHMENT_PV_PLIES)
                            _pb = board.copy()
                            _pb.push(move)
                            opp_pv_after_played = engine.get_principal_variation(_pb, depth=12, pv_length=PUNISHMENT_PV_PLIES)
                        board.push(move)  # redo
                        opp_fen_after = board.fen()
                        opponent_analysis.append(MoveEvaluation(
                            move_number=(move_number + 1) // 2,
                            move_san=move_san,
                            move_uci=move.uci(),
                            player=player,
                            fen_before=opp_fen_before,
                            eval_before=prev_eval,
                            eval_after=current_eval,
                            cp_loss=cp_loss,
                            cp_loss_basis=cp_loss_basis,
                            classification=classification,
                            best_move_san=best_move_san if best_move != move else move_san,
                            best_move_uci=best_move.uci() if best_move != move else move.uci(),
                            is_mate_before=prev_mate is not None,
                            is_mate_after=current_mate is not None,
                            mate_in_before=prev_mate,
                            mate_in_after=current_mate,
                            pv_after_played=opp_pv_after_played,
                            pv_after_best=opp_pv_after_best,
                            # The floor line, which the user side has had
                            # since this morning and this side had not: 0 of
                            # 84 opponent moves across five re-analysed games
                            # carried one, against 185 of 187 user moves. It
                            # is the same `current_eval` search that already
                            # ran for this move, so it costs nothing, and
                            # without it purposes_for has no line at all on
                            # the 2,075 opponent cards in the corpus.
                            eval_line_played=eval_line_played,
                            threat_after_played=None,
                            fen_after=opp_fen_after,
                            is_turning_point=False,
                            eval_swing=abs(current_eval - prev_eval),
                            is_sacrifice=False,
                            is_brilliant=False,
                            is_opponent_move=True,
                        ))

                # Update previous evaluation for next iteration
                prev_eval, prev_mate = next_from
        
        # Calculate accuracies using CAPS2-style scoring
        accuracy_white = calculate_accuracy(white_cp_losses, white_classifications)
        accuracy_black = calculate_accuracy(black_cp_losses, black_classifications)
        
        # User-specific stats. moves_analysis is user-only (opp records live
        # in opponent_analysis); the filter is defensive but a no-op now.
        user_moves = [m for m in moves_analysis if not getattr(m, "is_opponent_move", False)]
        user_blunders = sum(1 for m in user_moves if m.classification == MoveClassification.BLUNDER)
        user_mistakes = sum(1 for m in user_moves if m.classification == MoveClassification.MISTAKE)
        user_inaccuracies = sum(1 for m in user_moves if m.classification == MoveClassification.INACCURACY)
        user_best_moves = sum(1 for m in user_moves if m.classification in (MoveClassification.BEST, MoveClassification.BRILLIANT))
        user_excellent = sum(1 for m in user_moves if m.classification == MoveClassification.EXCELLENT)
        user_brilliant = sum(1 for m in user_moves if m.classification == MoveClassification.BRILLIANT)
        user_sacrifices = sum(1 for m in user_moves if m.is_sacrifice)

        user_cp_losses = white_cp_losses if user_color == "white" else black_cp_losses
        user_accuracy = accuracy_white if user_color == "white" else accuracy_black

        def _serialize_move(m):
            return {
                "move_number": m.move_number,
                "move": m.move_san,
                "move_uci": m.move_uci,
                "fen_before": m.fen_before,
                "fen_after": m.fen_after,
                "evaluation": m.classification,
                "cp_loss": m.cp_loss,
                "cp_loss_basis": m.cp_loss_basis,
                "eval_before": m.eval_before,
                "eval_after": m.eval_after,
                "eval_swing": m.eval_swing,
                "best_move": m.best_move_san,
                "best_move_uci": m.best_move_uci,
                "is_best": m.cp_loss <= CP_THRESHOLDS["excellent"],
                "is_turning_point": m.is_turning_point,
                "mate_info": {
                    "before": m.mate_in_before,
                    "after": m.mate_in_after
                } if m.is_mate_before or m.is_mate_after else None,
                # PV data for explaining WHY moves are good/bad
                "pv_after_played": m.pv_after_played,   # Line showing the problem
                "pv_after_best": m.pv_after_best,       # Line showing better continuation
                "threat": m.threat_after_played,        # Immediate threat opponent has
                # The opponent's best replies, with evals, and whether the top
                # one is clearly best.
                #
                # These were COMPUTED and then dropped here: the dataclass
                # declares them, analyze_game_with_stockfish fills them from
                # get_top_replies, and this serialiser did not copy them out.
                # Measured 2026-10-22 across every analysis era -- May, June,
                # September, October -- `opp_replies` is present on 0.0% of
                # stored moves. Paid for at depth 18 and thrown away.
                #
                # It is the only field that separates "they win your rook"
                # from "they MIGHT win your rook": whether the punishment is
                # forced, or one of several replies of roughly equal value.
                # Without it every punishment claim is an overclaim by
                # default. See docs/engine_output_spec.md section 3.2.
                "opp_replies": m.opp_replies,
                "opp_reply_is_clear": m.opp_reply_is_clear,
                # The floor: a line on EVERY move, good ones included, taken
                # from the evaluation search that already ran. Good moves are
                # 70% of a game and 91.8% of them carried no line at all,
                # which is why the engine had nothing to say about most of
                # what a player did -- including what they did right.
                #
                # Deliberately NOT merged into pv_after_played. That field
                # feeds the arrow builder and the caption layer, and both are
                # working; a separate key means adding this changes no
                # existing card and moves no existing arrow.
                "eval_line_played": m.eval_line_played,
                # "was this the only move, or one of several?" -- a different
                # lesson from "this was best", and one nothing could tell
                # before. Mohit asked for it explicitly, at 3x on the faulted
                # moves it is computed for.
                "candidates": m.candidates,
                "best_is_only_move": m.best_is_only_move,
                # Brilliant move data
                "is_sacrifice": m.is_sacrifice,
                "is_brilliant": m.is_brilliant,
                # 2026-06-06: marks opponent mistake/blunder records.
                "is_opponent_move": m.is_opponent_move,
            }

        return {
            "success": True,
            # How this game was searched. Stored with the analysis so the
            # question "how many engines did a student's first game get?" is
            # answered from the game itself, not from a container's env.
            "engine_workers": workers,
            "prefetch_seconds": round(prefetch_seconds, 2),
            "moves": [_serialize_move(m) for m in moves_analysis],
            # 2026-06-06: opponent mistake/blunder detail (best_move + PV),
            # kept separate from user `moves`. The V5 caption layer merges
            # these into its FEN-keyed eval_lookup so opp captions can
            # explain WHY (missed capture, missed mate, bad trade).
            "opponent_moves": [_serialize_move(m) for m in opponent_analysis],
            "user_stats": {
                "blunders": user_blunders,
                "mistakes": user_mistakes,
                "inaccuracies": user_inaccuracies,
                "best_moves": user_best_moves,
                "excellent_moves": user_excellent,
                "brilliant_moves": user_brilliant,
                "sacrifices": user_sacrifices,
                "accuracy": user_accuracy,
                "avg_cp_loss": round(sum(user_cp_losses) / len(user_cp_losses), 1) if user_cp_losses else 0
            },
            "game_stats": {
                "total_moves": move_number,
                "blunders": blunders,
                "mistakes": mistakes,
                "inaccuracies": inaccuracies,
                "best_moves": best_moves,
                "excellent_moves": excellent_moves,
                "accuracy_white": accuracy_white,
                "accuracy_black": accuracy_black
            }
        }
        
    except Exception as e:
        logger.error(f"Stockfish analysis failed: {e}")
        return {"success": False, "error": str(e)}


def get_position_evaluation(fen: str, depth: int = DEFAULT_DEPTH) -> Dict[str, Any]:
    """
    Evaluate a single position from FEN.
    
    Args:
        fen: Position in FEN notation
        depth: Analysis depth
    
    Returns:
        Evaluation and best move for the position
    """
    try:
        board = chess.Board(fen)
        
        with StockfishEngine() as engine:
            eval_score, mate_in = engine.evaluate_position(board, depth)
            best_move, _, _ = engine.get_best_move(board, depth)
            
            return {
                "success": True,
                "fen": fen,
                "evaluation": {
                    "centipawns": eval_score,
                    "mate_in": mate_in,
                    "is_mate": mate_in is not None
                },
                "best_move": {
                    "san": board.san(best_move),
                    "uci": best_move.uci()
                },
                "turn": "white" if board.turn == chess.WHITE else "black"
            }
    except Exception as e:
        logger.error(f"Position evaluation failed: {e}")
        return {"success": False, "error": str(e)}


def get_best_moves_for_position(fen: str, num_moves: int = 3, depth: int = DEFAULT_DEPTH) -> Dict[str, Any]:
    """
    Get multiple best moves for a position (for showing alternatives).
    
    Args:
        fen: Position in FEN notation
        num_moves: Number of top moves to return
        depth: Analysis depth
    
    Returns:
        Top moves with evaluations
    """
    try:
        board = chess.Board(fen)
        
        with StockfishEngine() as engine:
            # MultiPV is passed to analyse() below and NOT configured here.
            # python-chess manages that option itself and raises
            # "cannot set MultiPV which is automatically managed" if you set
            # it directly -- so the configure() call that used to sit here
            # made this function raise on EVERY invocation. It returned
            # {"success": False} every time from 2026-02-04 until this fix,
            # which is why `pv_top_moves` was always empty and the
            # punish-the-blunder puzzle never once fired in a coached game.
            info = engine.engine.analyse(
                board,
                chess.engine.Limit(depth=depth),
                multipv=num_moves,
            )
            
            moves = []
            for line in info:
                if "pv" in line and len(line["pv"]) > 0:
                    move = line["pv"][0]
                    score = line["score"].white()
                    
                    moves.append({
                        "move_san": board.san(move),
                        "move_uci": move.uci(),
                        "evaluation": score.score() if not score.is_mate() else None,
                        "mate_in": score.mate() if score.is_mate() else None
                    })
            
            return {
                "success": True,
                "fen": fen,
                "top_moves": moves
            }
    except Exception as e:
        logger.error(f"Multi-move analysis failed: {e}")
        return {"success": False, "error": str(e)}


# Quick test function
if __name__ == "__main__":
    # Test with a simple position
    test_fen = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq e3 0 1"
    print("Testing position evaluation...")
    result = get_position_evaluation(test_fen)
    print(f"Result: {result}")
    
    # Test with a sample game
    test_pgn = """
    1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 4. Ba4 Nf6 5. O-O Be7 6. Re1 b5 7. Bb3 d6 8. c3 O-O
    """
    print("\nTesting game analysis...")
    result = analyze_game_with_stockfish(test_pgn, "white", depth=12)
    print(f"Result: {result}")
