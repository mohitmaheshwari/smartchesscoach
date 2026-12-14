"""
Coach Opponent - Engine that plays against the user

Step 1: Simple strongest-move engine using Stockfish.

Later phases will add:
- Pedagogical opponent (creates instructive scenarios)
- Difficulty matching
- Intentional mistake creation for teaching moments

Key principle: Don't overengineer in early iteration.
Interception matters more than fancy opponent weighting.

Skill Level to Rating approximation:
- Skill 0: ~800 Elo
- Skill 5: ~1200 Elo
- Skill 10: ~1600 Elo
- Skill 15: ~2000 Elo
- Skill 20: ~3200+ Elo (full strength)
"""

import chess
import chess.engine
import asyncio
import logging
import os
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)
from concurrent.futures import ThreadPoolExecutor

from config import STOCKFISH_PATH as _CONFIGURED_STOCKFISH_PATH
STOCKFISH_PATH = _CONFIGURED_STOCKFISH_PATH or "/usr/games/stockfish"

# Mohit 2026-06-03 — UCI_Elo migration. Stockfish 16+ supports
# UCI_LimitStrength + UCI_Elo for human-calibrated strength. UCI_Elo
# range is 1320-3190 (lower bound is Stockfish's calibration floor).
# Below 1320 we fall back to Skill Level — UCI_Elo can't represent
# weaker than that. The env flag below gates the migration so we can
# A/B feel vs the existing Skill Level behaviour.
PWC_COACH_USE_UCI_ELO_FLAG = "PWC_COACH_USE_UCI_ELO"
PWC_HUMAN_POLICY_OPPONENT_FLAG = "PWC_HUMAN_POLICY_OPPONENT_ENABLED"
UCI_ELO_MIN = 1320
UCI_ELO_MAX = 3190


def _pwc_coach_uci_elo_enabled() -> bool:
    return os.environ.get(PWC_COACH_USE_UCI_ELO_FLAG, "false").lower() == "true"


def _pwc_human_policy_opponent_enabled() -> bool:
    return os.environ.get(PWC_HUMAN_POLICY_OPPONENT_FLAG, "false").lower() == "true"


def session_history_to_uci(
    entries: Sequence[Any], expected_fen: str
) -> Tuple[str, ...]:
    """Replay a PWC session history and return UCI only if it reaches the FEN."""
    board = chess.Board()
    moves = []
    try:
        for entry in entries or ():
            raw = entry
            if isinstance(entry, Mapping):
                raw = (
                    entry.get("move_uci")
                    or entry.get("uci")
                    or entry.get("move")
                    or entry.get("move_san")
                    or entry.get("san")
                )
            if not raw:
                return ()
            try:
                move = chess.Move.from_uci(str(raw))
                if move not in board.legal_moves:
                    raise ValueError
            except ValueError:
                move = board.parse_san(str(raw))
            moves.append(move.uci())
            board.push(move)
        reached = " ".join(board.fen().split()[:4])
        expected = " ".join(chess.Board(expected_fen).fen().split()[:4])
        return tuple(moves) if reached == expected else ()
    except (ValueError, TypeError):
        return ()


# ── Teaching opponent (docs/teaching_opponent_scope.md) ──────────────────────
# A teaching opponent should be weak in DEPTH, not weak in FUNDAMENTALS. Stockfish
# skill 0 is the opposite — near-random, and it MISSES free material, so a beginner
# who hangs a piece is never punished and never learns (that's the whole lesson).
# Two adjustments, both behind PWC_TEACHING_OPPONENT:
#   1. a skill FLOOR so the opponent never plays random junk, and
#   2. a PUNISH-OVERRIDE: if the student left material hanging (>= the floor) and
#      the weak engine's move ignores it, take it. Mirror of the blunder guard.
PWC_TEACHING_OPPONENT_FLAG = "PWC_TEACHING_OPPONENT"
TEACHING_SKILL_FLOOR = 3
# Hard coach strength floor — Mohit 2026-07-09: "the coach should never play
# less than 1500." A coach that blunders like a 1200 undermines the lesson;
# it must play solid, punishing chess so the student's mistakes are always
# answered. Applied to the STRENGTH derivation (skill level + UCI_Elo), NOT to
# the displayed user rating. 1500 -> skill 10 (~1600) on the skill path, or
# exactly 1500 UCI_Elo when that mode is on.
COACH_MIN_RATING = 1500
# Data-locked 2026-07-06: the SEE-hang histogram is bimodal — a pawn cluster at
# 100-199 and piece hangs at 300+, with a valley at 200-299. 200cp punishes every
# piece+ hang and clear material win while letting single-pawn slips go (keeps the
# opponent beatable, focuses the lesson on real blunders). NOT guessed — see the
# histogram in the scope doc.
PUNISH_FLOOR_CP = 200


def _pwc_teaching_opponent_enabled() -> bool:
    return os.environ.get(PWC_TEACHING_OPPONENT_FLAG, "false").lower() == "true"


def rating_to_uci_elo(user_rating: int) -> Optional[int]:
    """Map user rating to Stockfish UCI_Elo target, or None when the
    rating is below UCI_Elo's calibration floor (caller should fall
    back to Skill Level)."""
    if user_rating < UCI_ELO_MIN:
        return None
    return max(UCI_ELO_MIN, min(UCI_ELO_MAX, int(user_rating)))

# Thread pool for Stockfish calls (blocking)
_executor = ThreadPoolExecutor(max_workers=2)

def opponent_strength_record(user_rating: Any, game_mode: str, human: bool = False) -> Dict[str, Any]:
    """What the opponent actually is for this session, stored once at start
    (docs/coaching_intelligence_scope.md, 1b). The same derivation as
    CoachOpponent.__init__, so the record cannot drift from the engine:
    rating after the floor, the skill level that rating gives, the teaching
    backstop, UCI_Elo when on, and which engine path the mode uses (play mode:
    the weakened engine; coach mode: the teaching selector, which ranks
    unweakened depth-10 lines). `coach_skill_level` on the session is the
    pre-floor value and does not describe the opponent."""
    rating = int(user_rating or COACH_MIN_RATING)
    human_path = human and game_mode != "play"
    # The human-move opponent plays at the player's own rating: no floor.
    strength = rating if human_path else max(rating, COACH_MIN_RATING)
    skill = rating_to_skill_level(strength)
    if _pwc_teaching_opponent_enabled() and skill < TEACHING_SKILL_FLOOR:
        skill = TEACHING_SKILL_FLOOR
    return {
        "version": 1,
        "player_rating": rating,
        "floor": COACH_MIN_RATING,
        "floor_applied": (not human_path) and rating < COACH_MIN_RATING,
        "strength_rating": strength,
        "skill_level": skill,
        "uci_elo": rating_to_uci_elo(strength) if _pwc_coach_uci_elo_enabled() else None,
        # The human-move opponent (scope 1c) replaces the teaching selector in
        # coach mode only; play mode keeps the weakened engine.
        "engine_path": ("weakened_engine" if game_mode == "play" else "human_policy" if human else "teaching_selector"),
        "human_target_rating": rating if (human and game_mode != "play") else None,
        "punish": _pwc_teaching_opponent_enabled(),
        "blunder_guard": os.environ.get("PWC_COACH_BLUNDER_GUARD", "false").lower() == "true",
    }


# Map user rating to Stockfish skill level (0-20)
def rating_to_skill_level(user_rating: int) -> int:
    """Convert user rating to Stockfish skill level"""
    if user_rating < 800:
        return 0
    elif user_rating < 1000:
        return 3
    elif user_rating < 1200:
        return 5
    elif user_rating < 1400:
        return 8
    elif user_rating < 1600:
        return 10
    elif user_rating < 1800:
        return 12
    elif user_rating < 2000:
        return 15
    elif user_rating < 2200:
        return 17
    else:
        return 20  # Full strength


class CoachOpponent:
    """
    Coach opponent engine.
    
    Plays at a skill level matched to the user's rating.
    Also provides position evaluation for the eval bar.
    """
    
    def __init__(self, user_rating: int = 1200, depth: int = 10, time_limit: float = 0.5):
        """
        Initialize coach opponent.

        Args:
            user_rating: User's rating to match difficulty
            depth: Search depth for Stockfish
            time_limit: Time limit per move in seconds
        """
        self.user_rating = user_rating
        # Coach strength floor (Mohit 2026-07-09): the coach never plays below
        # COACH_MIN_RATING, even against a weaker student — it must play solid,
        # punishing chess so mistakes always get answered. Floor the rating used
        # for STRENGTH only; self.user_rating stays the real value.
        _strength_rating = max(int(user_rating or COACH_MIN_RATING), COACH_MIN_RATING)
        self.skill_level = rating_to_skill_level(_strength_rating)
        # Legacy teaching-opponent skill floor — now a lower backstop beneath the
        # 1500 rating floor. Behind PWC_TEACHING_OPPONENT. docs/teaching_opponent_scope.md
        if _pwc_teaching_opponent_enabled() and self.skill_level < TEACHING_SKILL_FLOOR:
            self.skill_level = TEACHING_SKILL_FLOOR
        self.depth = depth
        self.time_limit = time_limit
        # Mohit 2026-06-03 — when PWC_COACH_USE_UCI_ELO=true AND the
        # user's rating is in UCI_Elo's range (1320+), prefer UCI_Elo
        # over Skill Level. Below 1320 we leave self.uci_elo=None and
        # fall back to Skill Level transparently.
        self.uci_elo = rating_to_uci_elo(_strength_rating) if _pwc_coach_uci_elo_enabled() else None
        self.last_human_policy_reason = "not_requested"
        self.last_human_policy_evidence = None
        # Set by the coach-mode routes when the human-move opponent is on for
        # this player (coach_play/human_opponent.py, scope 1c).
        self.human_user_id: Optional[str] = None
        # Set when the student is practising an opening from a position
        # (services/opening_practice_play.py).
        self.opening_practice: Optional[dict] = None
    
    async def get_move(
        self, fen: str, history_uci: Sequence[str] = ()
    ) -> Optional[str]:
        """
        Get the coach's move for a given position.
        
        Args:
            fen: Current position in FEN notation
        
        Returns:
            Move in SAN notation, or None if no legal moves
        """
        loop = asyncio.get_event_loop()
        try:
            move = await loop.run_in_executor(
                _executor,
                self._get_move_sync,
                fen,
                tuple(history_uci or ()),
            )
            return move
        except Exception as e:
            print(f"CoachOpponent error: {e}")
            return self._get_fallback_move(fen)
    
    async def get_evaluation(self, fen: str) -> Tuple[float, Optional[int]]:
        """
        Get position evaluation.
        
        Args:
            fen: Position in FEN notation
        
        Returns:
            Tuple of (eval_score, mate_in) where:
            - eval_score: Centipawn score from white's perspective (e.g., 1.5 = +1.5 pawns for white)
            - mate_in: Number of moves to mate (positive = white mates, negative = black mates), or None
        """
        loop = asyncio.get_event_loop()
        try:
            result = await loop.run_in_executor(
                _executor,
                self._get_eval_sync,
                fen
            )
            return result
        except Exception as e:
            print(f"Evaluation error: {e}")
            return (0.0, None)
    
    def _get_move_sync(
        self, fen: str, history_uci: Sequence[str] = ()
    ) -> Optional[str]:
        """Synchronous Stockfish call with skill level.

        Uses the shared warm engine pool (services.engine_pool) — avoids ~200ms
        of popen_uci spawn cost that was previously paid on every coach turn.
        Falls back to a fresh popen_uci if the warm engine is unavailable.
        """
        board = chess.Board(fen)
        if board.is_game_over():
            return None

        proposed = None

        # ─── WARM ENGINE PATH (fast — no process spawn) ───
        try:
            from services.engine_pool import warm_engine_scope
            with warm_engine_scope(skill_level=self.skill_level, uci_elo=self.uci_elo) as engine:
                result = engine.play(
                    board,
                    chess.engine.Limit(time=self.time_limit, depth=self.depth),
                )
                proposed = result.move if result else None
        except chess.engine.EngineTerminatedError:
            # warm_engine_scope already restarted it; fall through to spawn path
            pass
        except Exception as e:
            logger.debug(f"warm engine path failed for coach move, falling back: {e}")

        # ─── COLD FALLBACK (only if warm engine is broken) ───
        if proposed is None:
            try:
                with chess.engine.SimpleEngine.popen_uci(STOCKFISH_PATH) as engine:
                    # Mohit 2026-06-03 — prefer UCI_Elo when the flag is on
                    # and rating is in range; else fall back to Skill Level.
                    if self.uci_elo is not None:
                        try:
                            engine.configure({
                                "UCI_LimitStrength": True,
                                "UCI_Elo": int(self.uci_elo),
                            })
                        except Exception as cfg_err:
                            logger.debug(f"UCI_Elo configure failed in cold path, using Skill Level: {cfg_err}")
                            engine.configure({"Skill Level": self.skill_level})
                    else:
                        engine.configure({"Skill Level": self.skill_level})
                    result = engine.play(
                        board,
                        chess.engine.Limit(time=self.time_limit, depth=self.depth)
                    )
                    proposed = result.move if result else None
            except Exception as e:
                print(f"Stockfish error: {e}")
                return self._get_fallback_move(fen)

        if proposed is None:
            return None

        # ─── BLUNDER GUARD (the soundness floor) ───
        # docs/coach_blunder_guard_scope.md. The weakened engine occasionally hangs
        # a piece/queen (inhuman, trust-breaking). The guard replaces a catastrophe
        # with a sound move while leaving the coach's calibrated, beatable mistakes
        # intact. Behind PWC_COACH_BLUNDER_GUARD (default off).
        human_evidence = self._derive_human_policy(board, history_uci)
        proposed = self._apply_blunder_guard(
            board, proposed, human_policy_evidence=human_evidence
        )
        # ─── PUNISH-OVERRIDE (the mirror of the blunder guard) ───
        # If the student left material hanging and the weak engine ignored it,
        # take it — that consequence is where the learning lives.
        proposed = self._apply_punish_override(board, proposed)
        return board.san(proposed)

    def _apply_punish_override(self, board: chess.Board, proposed: chess.Move) -> chess.Move:
        """If enabled: when the side to move (the coach) can win >= PUNISH_FLOOR_CP
        of material with a single capture (SEE) and the proposed move doesn't already
        grab it, substitute the capture. Punishes the student's hangs so the lesson
        lands — a teaching opponent must be sound in fundamentals even when weak in
        depth. One-move SEE only (deliberately not a multi-move tactician).
        docs/teaching_opponent_scope.md"""
        if not _pwc_teaching_opponent_enabled():
            return proposed
        try:
            from coach_play.coach_blunder_guard import see_gain, material_hung_after
            best_cap, best_gain = None, 0
            for mv in board.legal_moves:
                if board.is_capture(mv):
                    g = see_gain(board, mv)
                    if g > best_gain:
                        best_gain, best_cap = g, mv
            if best_cap is None or best_gain < PUNISH_FLOOR_CP:
                return proposed
            # Already grabbing material >= floor? leave the engine's move alone.
            prop_gain = see_gain(board, proposed) if board.is_capture(proposed) else 0
            if prop_gain >= PUNISH_FLOOR_CP:
                return proposed
            # Don't punish into a desperado: skip if the capture hands back more than
            # it wins (SEE on the target square can't see a loose piece elsewhere).
            given_back, _ = material_hung_after(board, best_cap)
            if given_back >= best_gain:
                return proposed
            logger.info(
                f"[punish_override] {board.san(proposed)} -> {board.san(best_cap)} "
                f"(takes {best_gain}cp the student hung)"
            )
            return best_cap
        except Exception as e:
            logger.warning(f"[punish_override] failed, keeping proposed move: {e}")
            return proposed

    def _derive_human_policy(
        self, board: chess.Board, history_uci: Sequence[str]
    ):
        self.last_human_policy_reason = "disabled"
        self.last_human_policy_evidence = None
        if not _pwc_human_policy_opponent_enabled():
            return None
        try:
            from services.human_behavior_engine import MoveContext
            from services.human_policy_runtime import derive_human_policy_evidence
            evidence, reason = derive_human_policy_evidence(
                MoveContext(
                    fen=board.fen(),
                    player_elo=int(self.user_rating),
                    opponent_elo=int(self.user_rating),
                    time_control="pwc",
                    history_uci=tuple(history_uci or ()),
                    clock_seconds=None,
                    clock_fraction=None,
                    move_number=board.fullmove_number,
                )
            )
            self.last_human_policy_reason = reason
            self.last_human_policy_evidence = evidence
            return evidence
        except Exception as exc:
            self.last_human_policy_reason = "runtime_failure"
            logger.warning(f"[human_policy] PWC inference failed; using legacy move: {exc}")
            return None

    def _apply_blunder_guard(
        self,
        board: chess.Board,
        proposed: chess.Move,
        *,
        human_policy_evidence=None,
        strict: bool = False,
    ) -> chess.Move:
        """If enabled, veto a catastrophic coach move (free piece hang / forced
        rook+ loss / walk into mate) and substitute a sound one. Uses a FULL-STRENGTH
        analysis (not the weakened engine) so the eval is accurate."""
        if (
            os.environ.get("PWC_COACH_BLUNDER_GUARD", "false").lower() != "true"
            and human_policy_evidence is None
        ):
            return proposed
        try:
            from coach_play.coach_blunder_guard import select_sound_coach_move
            from services.engine_pool import warm_engine_scope
            # The guard's eval has to BE the truth, so ask for full strength
            # explicitly. Passing no skill_level/uci_elo was assumed to mean
            # full strength, but it only means "don't change it" -- and the
            # borrow at line ~293 above deliberately weakens this same shared
            # engine to the student's rating. Its reset runs in a bare except,
            # so one silent failure there left the blunder guard judging the
            # coach's move at ~1200 strength and vetoing nothing. 2026-12-09.
            with warm_engine_scope(full_strength=True) as strong:
                final, guarded = select_sound_coach_move(
                    strong,
                    board,
                    proposed,
                    human_policy_evidence=human_policy_evidence,
                )
            if guarded:
                logger.info(
                    f"[blunder_guard] vetoed {board.san(proposed)} -> {board.san(final)}"
                )
            return final
        except Exception as e:
            if strict:
                raise
            logger.warning(f"[blunder_guard] failed, keeping proposed move: {e}")
            return proposed

    def _safeguarded(self, fen: str, san: str) -> str:
        """A human opponent's move after the same two safeguards the ordinary
        opponent's moves get. Blocking. Raises when the guard cannot run."""
        board = chess.Board(fen)
        move = self._apply_blunder_guard(board, board.parse_san(san), strict=True)
        return board.san(self._apply_punish_override(board, move))
    
    def _get_eval_sync(self, fen: str) -> Tuple[float, Optional[int]]:
        """The position's evaluation, in pawns from white's side, and mate-in if any.

        Borrows the shared warm engine, like _get_move_sync above. This one was
        never converted and stayed on popen_uci, which made it the most expensive
        step left on the coach's reply path: measured 0.754s, 0.864s and 1.780s on
        three positions from a real game, against 0.061-0.082s for the warm
        get_move beside it. The depth-12 search is a few tens of milliseconds; the
        rest was starting and stopping a process. 2026-12-09.

        full_strength because this number is STORED as the position's evaluation
        and read back by the post-game analysis, so it must not inherit the
        weakening get_move deliberately applies to that same shared engine.
        """
        board = chess.Board(fen)

        def _read(engine):
            info = engine.analyse(board, chess.engine.Limit(depth=12, time=0.3))
            return info.get("score")

        score = None
        try:
            from services.engine_pool import warm_engine_scope
            with warm_engine_scope(full_strength=True) as engine:
                score = _read(engine)
        except Exception as e:
            logger.info("coach eval: warm engine unavailable (%s); spawning one", e)
            try:
                with chess.engine.SimpleEngine.popen_uci(STOCKFISH_PATH) as engine:
                    score = _read(engine)
            except Exception as e2:
                print(f"Eval error: {e2}")
                return (0.0, None)

        if not score:
            return (0.0, None)

        pov_score = score.white()  # Always from white's perspective
        if pov_score.is_mate():
            mate_in = pov_score.mate()
            # Cap eval at +/-10 for display purposes when mate
            return (10.0 if mate_in > 0 else -10.0, mate_in)

        cp = pov_score.score()
        eval_score = cp / 100.0 if cp else 0.0
        return (max(-10.0, min(10.0, eval_score)), None)

    def _get_fallback_move(self, fen: str) -> Optional[str]:
        """Fallback: return first legal move"""
        try:
            board = chess.Board(fen)
            legal_moves = list(board.legal_moves)
            if legal_moves:
                return board.san(legal_moves[0])
        except Exception:
            pass
        return None


class PedagogicalOpponent(CoachOpponent):
    """
    Pedagogical opponent that creates instructive scenarios.
    
    Uses the Teaching Move Selector to choose moves that:
    - Create learning opportunities
    - Match the student's level and weaknesses
    - Teach specific concepts based on game phase
    - Guide games toward known openings for teaching
    - Adapt opening complexity to user rating
    
    The coach plays TO TEACH, not to crush.
    """
    
    # Opening complexity ratings (1-5, where 1=beginner, 5=advanced)
    OPENING_COMPLEXITY = {
        "italian_game": 2,      # Simple, good for beginners
        "london_system": 1,     # Very simple, solid
        "caro_kann": 2,         # Solid, straightforward
        "french_defense": 3,    # Moderate complexity, pawn chains
        "scandinavian_defense": 2,  # Simple but queen out early
        "philidor_defense": 2,  # Solid, passive
        "sicilian_defense": 4,  # Complex, many variations
        "ruy_lopez": 4,         # Deep theory, complex
        "queens_gambit": 3,     # Moderate, positional
    }
    
    # Rating thresholds for opening complexity
    # Below 1000: complexity 1-2 only
    # 1000-1400: complexity 1-3
    # 1400-1800: complexity 1-4
    # Above 1800: all openings
    
    # === COACH PLAYS WHITE (user is Black) ===
    # These are the coach's first moves to guide into openings
    WHITE_OPENING_MOVES = {
        # Beginner-friendly (rating < 1200)
        "beginner": [
            ("e4", ["italian_game", "philidor_defense"]),  # e4 leads to Italian/Philidor
            ("d4", ["london_system", "queens_gambit"]),     # d4 leads to London/QG
        ],
        # Intermediate (1200-1600)
        "intermediate": [
            ("e4", ["italian_game", "french_defense", "caro_kann", "scandinavian_defense"]),
            ("d4", ["queens_gambit", "london_system"]),
            ("Nf3", ["ruy_lopez"]),  # Reti-style into Ruy Lopez
        ],
        # Advanced (1600+)
        "advanced": [
            ("e4", ["sicilian_defense", "french_defense", "caro_kann", "ruy_lopez"]),
            ("d4", ["queens_gambit"]),
        ],
    }
    
    # === COACH PLAYS BLACK (user is White) ===
    # Response moves based on what user plays
    BLACK_RESPONSES = {
        # When user plays e4
        "e4": {
            "beginner": ["e5", "e6"],           # Italian/Philidor path, French
            "intermediate": ["e5", "c6", "e6", "d5"],  # + Caro-Kann, Scandinavian
            "advanced": ["c5", "e6", "c6", "e5"],      # Sicilian priority for advanced
        },
        # When user plays d4
        "d4": {
            "beginner": ["d5"],                 # Simple Queen's Gambit
            "intermediate": ["d5", "Nf6"],      # + Indian setups
            "advanced": ["d5", "Nf6"],
        },
        # When user plays Nf3
        "Nf3": {
            "beginner": ["d5"],
            "intermediate": ["d5", "Nf6"],
            "advanced": ["d5", "c5", "Nf6"],
        },
        # When user plays c4
        "c4": {
            "beginner": ["e5"],
            "intermediate": ["e5", "Nf6"],
            "advanced": ["e5", "c5", "Nf6"],
        },
    }
    
    # Continuation moves to complete opening detection
    OPENING_CONTINUATIONS = {
        # Italian Game / Ruy Lopez path (user White, coach Black)
        ("e4", "e5", "Nf3"): "Nc6",      # Leads to Italian (Bc4) or Ruy Lopez (Bb5)
        ("e4", "e5", "Nf3", "Nc6", "Bc4"): "Bc5",  # Italian Game main line
        ("e4", "e5", "Nf3", "Nc6", "Bb5"): "a6",   # Ruy Lopez Morphy Defense
        
        # Sicilian paths
        ("e4", "c5", "Nf3"): "d6",       # Sicilian Najdorf/Dragon setup
        ("e4", "c5", "d4"): "cxd4",      # Open Sicilian
        ("e4", "c5", "Nc3"): "Nc6",      # Closed Sicilian
        
        # French Defense
        ("e4", "e6", "d4"): "d5",        # French main line
        
        # Caro-Kann
        ("e4", "c6", "d4"): "d5",        # Caro-Kann main line
        
        # Scandinavian
        ("e4", "d5", "exd5"): "Qxd5",    # Scandinavian main line
        
        # Queen's Gambit
        ("d4", "d5", "c4"): "e6",        # QGD
        
        # Philidor
        ("e4", "e5", "Nf3", "d6"): "d4", # Philidor main line (coach as White)
        
        # London System (coach as White)
        ("d4", "d5", "Bf4"): "Nf6",      # London main line
        ("d4", "Nf6", "Bf4"): "e6",      # London vs Indian
    }
    
    def __init__(
        self,
        user_rating: int = 1200,
        teaching_mode: str = "balanced",
        student_weaknesses: list = None,
        teaching_focus: str = None,
        move_history: list = None,
        user_color: str = "white",  # What color is the USER playing
        last_game_violations: list = None,  # Learning loop: previous session's violations
    ):
        """
        Initialize pedagogical opponent.

        Args:
            user_rating: User's estimated rating for difficulty matching
            teaching_mode: "challenging", "balanced", or "supportive"
            student_weaknesses: List of weakness areas to target
            teaching_focus: Specific concept to teach (optional)
            move_history: List of moves played so far (for opening guidance)
            user_color: What color the user is playing ("white" or "black")
            last_game_violations: Fundamental violations from previous game (learning loop)
        """
        super().__init__(user_rating=user_rating)
        self.teaching_mode = teaching_mode
        self.student_weaknesses = student_weaknesses or []
        self.teaching_focus = teaching_focus
        self.last_teaching_context = {}
        self.move_history = move_history or []
        self.user_color = user_color.lower() if user_color else "white"
        self.last_game_violations = last_game_violations or []
        self.skill_tier = self._get_skill_tier(user_rating)
    
    def _get_skill_tier(self, rating: int) -> str:
        """Get skill tier based on rating for opening selection."""
        if rating < 1200:
            return "beginner"
        elif rating < 1600:
            return "intermediate"
        else:
            return "advanced"
    
    def _get_max_complexity(self) -> int:
        """Get maximum opening complexity for this user's rating."""
        if self.skill_tier == "beginner":
            return 2
        elif self.skill_tier == "intermediate":
            return 3
        else:
            return 5
    
    def _filter_openings_by_complexity(self, openings: list) -> list:
        """Filter openings to only include those appropriate for user's level."""
        max_complexity = self._get_max_complexity()
        return [op for op in openings if self.OPENING_COMPLEXITY.get(op, 3) <= max_complexity]
    
    def _get_opening_guided_move(self, fen: str) -> Optional[str]:
        """
        Get a move that guides toward a known opening (for early game).
        
        - Adapts to user's rating (simpler openings for beginners)
        - Works for both colors (coach as White or Black)
        - Only applies in the first 8 moves
        
        Returns None if no guided move is appropriate.
        """
        import random
        
        board = chess.Board(fen)
        move_count = len(self.move_history)
        
        # Only guide in the first 8 moves
        if move_count > 8:
            return None
        
        # Convert move history to tuple for lookup
        history_tuple = tuple(self.move_history)
        
        # Check for specific continuation first
        if history_tuple in self.OPENING_CONTINUATIONS:
            guided_move = self.OPENING_CONTINUATIONS[history_tuple]
            try:
                move = board.parse_san(guided_move)
                if move in board.legal_moves:
                    return guided_move
            except:
                pass
        
        # === COACH PLAYS WHITE (user is Black) ===
        # Coach makes the FIRST move
        if self.user_color == "black" and move_count == 0:
            # Select opening based on user's skill level
            opening_options = self.WHITE_OPENING_MOVES.get(self.skill_tier, [])
            if opening_options:
                random.shuffle(opening_options)
                for first_move, target_openings in opening_options:
                    # Filter by complexity
                    valid_openings = self._filter_openings_by_complexity(target_openings)
                    if valid_openings:
                        try:
                            move = board.parse_san(first_move)
                            if move in board.legal_moves:
                                return first_move
                        except:
                            continue
        
        # === COACH PLAYS BLACK (user is White) ===
        # Respond to user's move
        if self.user_color == "white" and move_count >= 1:
            last_user_move = self.move_history[-1] if self.move_history else None
            
            # Get response options for this user move
            if last_user_move and last_user_move in self.BLACK_RESPONSES:
                options = self.BLACK_RESPONSES[last_user_move].get(self.skill_tier, [])
                if options:
                    # Shuffle for variety
                    shuffled = options.copy()
                    random.shuffle(shuffled)
                    for option in shuffled:
                        try:
                            move = board.parse_san(option)
                            if move in board.legal_moves:
                                return option
                        except:
                            continue
        
        return None
    
    async def get_move(self, fen: str) -> Optional[str]:
        """
        Get pedagogical move using Teaching Move Selector v2.

        Pipeline:
        1. Opening guide (first few moves) — scripted opening lines
        2. V2 selector: intent-driven, position-based scoring
        3. Fallback: raw Stockfish

        Returns:
            Move in SAN notation
        """
        if self.opening_practice:
            from services.opening_practice_play import realistic_reply
            reply = realistic_reply(self.opening_practice, fen, len(self.move_history) // 2)
            if reply:
                self.last_teaching_context = {
                    "teaching_goal": "natural_play", "move_type": "opening_practice",
                    "is_best_move": None, "v2": False, "why_instructive": "",
                }
                return reply
        # HUMAN-MOVE OPPONENT (docs/coaching_intelligence_scope.md, 1c): a move
        # a person at the player's rating would play, sampled from Maia-2. Off
        # unless the player is in PWC_HUMAN_OPPONENT_USERS; any failure, or a
        # slow answer, falls through to the selector below. Its moves meet the
        # same safeguards as the selector's.
        if self.human_user_id:
            from coach_play import human_opponent
            if human_opponent.enabled_for(self.human_user_id):
                try:
                    rating = int(self.user_rating or 1200)
                    choice = await human_opponent.move_in_time(fen, rating, rating)
                    if choice:
                        safe = await asyncio.get_event_loop().run_in_executor(
                            _executor, self._safeguarded, fen, choice["san"])
                        if safe != choice["san"]:
                            choice = {**choice, "san": safe, "probability": None, "rank": None,
                                      "safeguard_replaced_it": True}
                except Exception:
                    # Also when the safeguard itself could not run: an
                    # unchecked human move is never played.
                    logger.exception("human opponent failed; using the teaching selector")
                    choice = None
                if choice:
                    self.last_teaching_context = human_opponent.teaching_context(choice)
                    return choice["san"]
        try:
            # OPENING GUIDE: In early game, prefer moves that lead to known openings
            # Scripted from move one, so it means nothing in a game that
            # began in the middle of an opening.
            guided_move = None if self.opening_practice else self._get_opening_guided_move(fen)
            if guided_move:
                self.last_teaching_context = {
                    "teaching_goal": "opening_guidance",
                    "why_instructive": "Following opening principles — develop pieces and control the center",
                    "concept_taught": "opening_principles",
                    "student_challenge": "Learn the opening ideas",
                    "is_best_move": True,
                    "move_type": "opening_guide",
                    "v2": True,  # Use v2 path so explanation is intent-driven
                    "v2_breakdown": {},
                    "human_policy": {
                        "used": False,
                        "reason": "scripted_opening",
                        "chess_authority": False,
                    },
                }
                print(f"[CoachOpponent] Using opening guide move: {guided_move} for FEN: {fen[:50]}...")
                return guided_move

            # V2 SELECTOR: position-based, intent-driven
            print(f"[CoachOpponent] Using TeachingMoveSelectorV2 for FEN: {fen[:50]}...")

            from coach_play.teaching.move_selector_v2 import TeachingMoveSelectorV2

            board = chess.Board(fen)
            coach_color = board.turn  # Coach is the side to move

            selector = TeachingMoveSelectorV2(user_rating=self.user_rating)
            result = selector.select_move(
                board=board,
                coach_color=coach_color,
                teaching_focus=self.teaching_focus,
                student_weaknesses=self.student_weaknesses,
                last_game_violations=self.last_game_violations,
            )

            # Store teaching context for later use
            self.last_teaching_context = {
                "teaching_goal": result.intent.value,
                "intent_reason": result.intent_reason,
                "why_instructive": result.score_breakdown.explanation,
                "concept_taught": result.intent.value,
                "student_challenge": f"What is the coach threatening with this move?",
                "is_best_move": result.eval_rank == 1,
                "move_type": result.intent.value,
                "eval_rank": result.eval_rank,
                "v2": True,
                "v2_breakdown": {
                    "raw_score": round(result.score_breakdown.raw_score, 3),
                    "engine_quality": round(result.score_breakdown.engine_quality, 3),
                    "final_score": round(result.score_breakdown.final_score, 3),
                    "sub_scores": {
                        k: round(v, 3) for k, v in result.score_breakdown.sub_scores.items()
                    },
                    "feasibility_fallbacks": result.feasibility_fallbacks,
                },
                # Opportunity tracking — what pattern did this move create?
                "created_opportunity": result.created_opportunity,
                "opportunity_details": result.opportunity_details,
            }

            selected_san = result.selected_san
            try:
                proposed = board.parse_san(selected_san)
                history_uci = session_history_to_uci(self.move_history, fen)
                human_evidence = self._derive_human_policy(board, history_uci)
                human_selected = self._apply_blunder_guard(
                    board,
                    proposed,
                    human_policy_evidence=human_evidence,
                )
                selected = self._apply_punish_override(board, human_selected)
                selected_san = board.san(selected)
                human_used = bool(
                    human_evidence is not None and human_selected != proposed
                )
                self.last_teaching_context["human_policy"] = {
                    "used": human_used,
                    "reason": self.last_human_policy_reason,
                    "provider": (human_evidence.provider if human_evidence else None),
                    "provider_version": (
                        human_evidence.provider_version if human_evidence else None
                    ),
                    "chess_authority": False,
                }
                if selected != proposed:
                    # The selector's intent/explanation describes `proposed`, not
                    # the safety/punish override. Never attach stale chess claims
                    # or a stale created-opportunity contract to the new move.
                    self.last_teaching_context.update({
                        "teaching_goal": "safe_human_like_reply",
                        "intent_reason": "This move keeps the position sound.",
                        "why_instructive": "The coach chose a natural move without giving away material.",
                        "concept_taught": None,
                        "is_best_move": None,
                        "move_type": "safe_human_like_reply",
                        "eval_rank": None,
                        "created_opportunity": None,
                        "opportunity_details": {},
                    })
            except Exception as _human_select_exc:
                logger.warning(
                    f"[human_policy] pedagogical selector fallback: {_human_select_exc}"
                )

            # What should the student do about it? Asked ONCE, on the move
            # actually being played -- after the blunder guard and the punish
            # override, which can both replace the selector's choice. Asking
            # before them would answer about a move nobody sees.
            #
            # The card that says "the coach left a piece loose, look for the
            # capture" is gated on this: without it the prompt came from a
            # static count of wood, and pointed the tester at Bxh8 when taking
            # loses (report_2026-12-14, item 5).
            try:
                board_after = board.copy()
                board_after.push(board.parse_san(selected_san))
                reply = selector.student_best_reply(board_after)
                self.last_teaching_context["student_best_reply"] = (
                    board_after.san(reply) if reply else None
                )
                self.last_teaching_context["student_best_reply_uci"] = (
                    reply.uci() if reply else None
                )
            except Exception as _reply_exc:
                logger.info(f"[SELECTOR-V2] no student reply searched: {_reply_exc}")
                self.last_teaching_context["student_best_reply"] = None
                self.last_teaching_context["student_best_reply_uci"] = None

            print(
                f"[CoachOpponent] V2 selected: {selected_san} "
                f"(intent={result.intent.value}, "
                f"score={result.score_breakdown.final_score:.2f}, "
                f"rank={result.eval_rank})"
            )
            return selected_san

        except Exception as e:
            print(f"Teaching Move Selector v2 error: {e}")
            import traceback
            traceback.print_exc()
            # Fallback to regular Stockfish move
            return await super().get_move(
                fen, session_history_to_uci(self.move_history, fen)
            )
    
    def get_teaching_context(self) -> dict:
        """Get the teaching context from the last move selection."""
        return self.last_teaching_context
    
    async def get_move_with_teaching(self, fen: str) -> Tuple[Optional[str], dict]:
        """
        Get move along with teaching content.
        
        Returns:
            Tuple of (move_san, teaching_context)
        """
        move = await self.get_move(fen)
        return move, self.last_teaching_context
