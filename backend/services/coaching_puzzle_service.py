"""
Coaching Puzzle Service - Prescribe training based on diagnosed weaknesses

This is the IMPROVEMENT engine:
1. Take user's diagnosed weaknesses (from pattern detection)
2. Surface puzzles from REAL games — user's own first, then community
3. Present with COACHING context — not just "solve this" but "here's WHY"
4. Track solve rate and connect back to improvement

Puzzle sources (product vision: closed-loop coaching, no external curation):
1. User's OWN games (positions where THEY made mistakes)
2. Community patterns (OTHER users' mistakes, rating-filtered)

External Lichess curated puzzles were removed on 2026-04-21 — the closed-loop
vision means every training surface pulls from real games only.
"""

import random
import logging
from typing import Dict, List, Optional, Any
from datetime import datetime

from services.puzzle_extraction_service import (
    FORCED_MATE_PATTERN,
    forced_mate_candidate,
    is_forced_mate_quality,
    verified_puzzle_admission_enforced,
    verdict_serves_pattern,
)
from services.verified_puzzle_admission import ADMISSION_VERSION, AdmissionStatus
from services.verified_puzzle_builder import (
    build_imported_game_verdict,
    build_position_verdict,
)

logger = logging.getLogger(__name__)


def _verified_pattern_from_verdict(verdict) -> str:
    """The drill label this proven answer is served under.

    Mirrors `stored_pattern_label` for a verdict that has not been persisted:
    a proven mate is reported as forced_mate so the card that asks the
    question and the pool that found the position agree on which lesson this
    is. The broad category underneath is unchanged.
    """
    if is_forced_mate_quality(verdict.quality_id):
        return FORCED_MATE_PATTERN
    return verdict.broad_category or "calculation_depth"


def _destination_safety_problem(fen: Optional[str], verdict: Dict) -> Optional[Dict]:
    """Name the game move that put a piece where it could be won, and who takes it.

    Read from the proven admission (played move + the detector's winning reply),
    replayed on the board, so every square and piece in the sentence is a board
    fact. None when the board does not replay, so the card keeps its old text.
    """
    import chess

    try:
        board = chess.Board(fen)
        played = chess.Move.from_uci(str(verdict.get("played_move_uci") or ""))
    except ValueError:
        return None
    if played not in board.legal_moves:
        return None
    mover = board.piece_at(played.from_square)
    piece = chess.piece_name(played.promotion or mover.piece_type)
    dest = chess.square_name(played.to_square)
    san = board.san(played)
    after = board.copy(stack=False)
    after.push(played)

    facts = verdict.get("detector_facts") or ()
    fact = facts[0] if facts and isinstance(facts[0], dict) else {}
    reply_uci = None
    sentence = f"You played {san} here, and your {piece} could be won on {dest}."
    try:
        reply = chess.Move.from_uci(str(fact.get("winning_reply_uci") or ""))
    except ValueError:
        reply = None
    if reply is not None and reply in after.legal_moves and reply.to_square == played.to_square:
        taker = after.piece_at(reply.from_square)
        reply_uci = reply.uci()
        sentence = (
            f"You played {san} here, and the {chess.piece_name(taker.piece_type)} on "
            f"{chess.square_name(reply.from_square)} could take your {piece} on {dest}."
        )
    return {"sentence": sentence, "played_uci": played.uci(), "reply_uci": reply_uci}


# How far above his own band a puzzle may be when his band has none on the idea.
IDEA_HARDER = 300


def idea_themes(idea: Dict[str, Any]) -> Dict[str, List[str]]:
    """The Lichess themes of an idea, as a query. A fork that ends in
    checkmate is a checkmate puzzle to the student solving it."""
    themes = list(idea["themes"])
    query = {"$in": themes}
    if not any(theme.startswith("mate") for theme in themes):
        query["$nin"] = ["mate", "mateIn1", "mateIn2", "mateIn3"]
    return query


def move_shows_idea(kind: Optional[str], board, move) -> bool:
    """Does the puzzle's first move show the idea its lesson taught?

    A puzzle's theme is about its whole line, and the student is asked for
    the first move. `kind` is `puzzles.first_move` in coaching_principles.json.
    """
    if not kind:
        return True
    if kind == "check":
        return board.gives_check(move)
    if kind == "capture":
        return board.is_capture(move)
    if kind == "line":
        from services.motif_alignment import alignment_after
        return alignment_after(board.fen(), move.uci()) is not None
    if kind == "fork":
        from services.tactic_opportunity import fork_candidates
        return move in fork_candidates(board)
    return False


def _verdict_matches_requested(verdict, pattern: str) -> bool:
    """Match a freshly adjudicated object before it has been persisted."""
    if pattern == FORCED_MATE_PATTERN:
        # Before the enforcement shortcut, which accepts everything: a mate
        # drill serving non-mates is worse than a mate drill serving nothing.
        return (
            verdict.status in {AdmissionStatus.SPECIFIC, AdmissionStatus.BROAD}
            and is_forced_mate_quality(verdict.quality_id)
        )
    if not verified_puzzle_admission_enforced():
        return True
    if verdict.status in {AdmissionStatus.SPECIFIC, AdmissionStatus.BROAD}:
        return verdict.broad_category == pattern
    return verdict.status == AdmissionStatus.GENERIC and pattern == "calculation_depth"

# Map our weakness patterns to Lichess puzzle themes
# Lichess themes: https://lichess.org/training/themes
# Includes BOTH legacy weakness names and the canonical CLAUDE.md
# cognitive_gap taxonomy so the picker can serve either.
WEAKNESS_TO_PUZZLE_THEMES = {
    # ── Motif names (from the tactics mastery card's "Drill {motif}" CTA) ──
    # These map 1:1 to Lichess theme names, so the Lichess source serves real,
    # curated motif puzzles. Own-game + community motif puzzles are built/verified
    # separately in the motif branch of get_prescribed_training (engine-confirmed
    # per puzzle). docs/motif_recognition_card_scope.md
    "fork":   ["fork"],
    "pin":    ["pin"],
    "skewer": ["skewer"],

    # ── Canonical cognitive_gap names (what the Mirror produces) ──
    "piece_safety":       ["hangingPiece", "trappedPiece", "capturingDefender"],
    # The four mate patterns below are the ones a 600-1500 actually meets.
    # They were unreachable from any weakness until 2026-09-24: present in the
    # 4.1M import, named by nothing. ~36k calibrated puzzles between them.
    # The obscure named mates (Opera, Pillsbury, Epaulette, Swallowtail,
    # Triangle, Vukovic, Balestra, Blind Swine, Kill Box, Morphy) are left out
    # on purpose -- they are tournament trivia at this rating, and a confident
    # irrelevant puzzle is worse than none.
    "king_safety":        ["kingsideAttack", "queensideAttack", "attackingF2F7",
                           "exposedKing", "defensiveMove", "backRankMate",
                           "smotheredMate", "anastasiaMate", "arabianMate",
                           "hookMate"],
    # "removeTheDefender" was named here from the day this dict was written and
    # matches ZERO of 4,110,434 lichess puzzles -- it is not a Lichess theme at
    # all. The real name is "capturingDefender" (30,468 rows), which this same
    # dict already uses correctly under piece_safety. So tactical_oversight has
    # been silently serving one theme fewer than intended. Counted on the live
    # collection, not assumed.
    "tactical_oversight": ["fork", "pin", "skewer", "discoveredAttack",
                           "deflection", "capturingDefender", "xRayAttack",
                           "interference", "attraction"],
    "missed_tactic":      ["fork", "pin", "skewer", "discoveredAttack",
                           "deflection", "mateIn2", "mateIn3"],
    # The mate drill. Own-game and community mates come from the proof, not
    # from a theme; this is only the Lichess fill tier, and it is capped at
    # mate-in-3 because the stored pool reaches mate-in-7 and "find mate in
    # seven" is not a drill for a 600-1500.
    "forced_mate":        ["mateIn1", "mateIn2", "mateIn3"],
    "calculation_depth":  ["long", "veryLong", "intermezzo", "quietMove",
                           "sacrifice", "mateIn3", "mateIn4"],
    "ignore_threat":      ["hangingPiece", "defensiveMove", "trappedPiece",
                           "attackingF2F7"],
    "endgame_technique":  ["endgame", "pawnEndgame", "rookEndgame",
                           "queenEndgame", "knightEndgame", "bishopEndgame",
                           "queenRookEndgame"],
    "opening_knowledge":  ["opening"],

    # ── Fine-grained DETECTOR concept ids (user_pattern_events.concept_id) ──
    # Added 2026-09-21 for the concept test (docs/teaching_loop_scope.md).
    # Before this, none of the detector concepts reached Lichess at all —
    # the mapping only spoke the coarse cognitive_gap vocabulary, so a test
    # on "queen_fork" had no calibrated pool to draw from.
    #
    # Only concepts with an HONEST theme match are listed. The positional
    # ones are deliberately absent (see the block below) — a wrong theme is
    # worse than no theme, because it serves a confident, irrelevant puzzle.
    "queen_fork":                    ["fork"],
    "queen_fork_capture_with_check": ["fork"],
    "TAC_FORK_PATTERN":              ["fork"],
    "TAC_DISCOVERED_PATTERN":        ["discoveredAttack"],
    "discovered_vacating_check":     ["discoveredCheck", "discoveredAttack"],
    "clearance_then_check":          ["clearance"],
    "clearance_for_attack":          ["clearance"],
    "trap_punishment":               ["trappedPiece"],
    "active_defense":                ["defensiveMove"],
    "defensive_pawn_push":           ["defensiveMove"],
    "stop_opp_pawn":                 ["advancedPawn", "defensiveMove"],
    "king_pawn_lifted":              ["exposedKing", "kingsideAttack"],
    "endgame_loose_pawn_attack":     ["hangingPiece", "pawnEndgame", "endgame"],
    "endgame_loose_pawn_capture":    ["hangingPiece", "endgame"],

    # These detector concepts are POSITIONAL and have no Lichess theme,
    # because Lichess puzzles are tactical. They are intentionally absent
    # so the picker falls through to own-game / user_pattern_events
    # positions, which are the only source that has them at all:
    #   same_piece_better_square (8,927 misses — the most-missed of all)
    #   knight_outpost           (5,160)
    #   pawn_kicks_piece         (4,558)
    #   attack_with_tempo        (1,265)
    #   knight_on_rim, un_developing, blocked_own_pawn
    #   OP_KNIGHT_ON_RIM / OP_SAME_PIECE_TWICE (opening-prefixed duplicates
    #     of knight_on_rim / same_piece_better_square; fold into those)

    # piece_activity, pawn_structure, time_pressure — no clean Lichess
    # theme support, intentionally absent. Picker falls back to community
    # puzzles or own-game positions for these.

    # ── Legacy weakness names (kept for back-compat with older callers) ──
    "missed_threat": ["hangingPiece", "trappedPiece", "defensiveMove"],
    "poor_piece_safety": ["hangingPiece", "trappedPiece", "skewer", "pin"],
    "tactical_blindness": ["fork", "discoveredAttack", "doubleCheck", "xRayAttack"],
    "failed_conversion": ["endgame", "queenEndgame", "rookEndgame", "pawnEndgame"],
    "positional_drift": ["quietMove", "zugzwang", "deflection"],
    "opening_inaccuracy": ["opening", "advancedPawn"],
    "time_trouble": ["short", "oneMove", "veryLong"],
    "missed_fork": ["fork", "knightEndgame"],
    "missed_pin": ["pin", "skewer"],
    "missed_discovery": ["discoveredAttack", "doubleCheck"],
    "back_rank": ["backRankMate", "mateIn1", "mateIn2"],
    "material_blunder": ["hangingPiece", "equality", "advantage"],
    "calculation_error": ["long", "veryLong"],
}

# Coaching context for each theme
THEME_COACHING_CONTEXT = {
    "hangingPiece": {
        "lesson": "Piece Safety",
        "what_to_look_for": "Before each move, scan the board: is any of my pieces undefended?",
        "why_this_matters": "You've been leaving pieces hanging. This drill trains you to spot undefended pieces."
    },
    "fork": {
        "lesson": "Double Attacks",
        "what_to_look_for": "Knights are fork masters. Look for squares where one piece can attack two targets.",
        "why_this_matters": "You've missed forks in your games. This trains your pattern recognition."
    },
    "pin": {
        "lesson": "Pinned Pieces",
        "what_to_look_for": "A pinned piece can't move without exposing a more valuable piece behind it.",
        "why_this_matters": "You've missed pins. Learn to spot pieces lined up on diagonals and files."
    },
    "discoveredAttack": {
        "lesson": "Discovered Attacks",
        "what_to_look_for": "Moving one piece reveals an attack from another. Double trouble!",
        "why_this_matters": "These are sneaky. Training helps you see the hidden attacker."
    },
    "backRankMate": {
        "lesson": "Back Rank Safety",
        "what_to_look_for": "Is your king trapped on the back rank? Can a rook or queen deliver mate?",
        "why_this_matters": "You've been vulnerable to back rank threats. Always have an escape square."
    },
    "defensiveMove": {
        "lesson": "Defensive Awareness",
        "what_to_look_for": "Before attacking, ask: what is my opponent threatening RIGHT NOW?",
        "why_this_matters": "You've missed opponent threats. This trains defensive vision."
    },
    "trappedPiece": {
        "lesson": "Trapped Pieces",
        "what_to_look_for": "A piece with no escape squares is a target. Don't let your pieces get cornered.",
        "why_this_matters": "You've had pieces trapped. Learn to keep escape routes open."
    },
    "endgame": {
        "lesson": "Endgame Technique",
        "what_to_look_for": "In endgames, king activity and pawn promotion are everything.",
        "why_this_matters": "You've struggled to convert winning positions. Endgame training is key."
    },
    "mateIn1": {
        "lesson": "Checkmate Patterns",
        "what_to_look_for": "The king has no escape AND no piece can block. That's mate!",
        "why_this_matters": "Quick mate puzzles sharpen your tactical vision."
    },
    "mateIn2": {
        "lesson": "Two-Move Checkmates",
        "what_to_look_for": "Find the forcing move that leads to unavoidable mate.",
        "why_this_matters": "Calculating two moves ahead is essential for improvement."
    },
}

# Coaching copy keyed on the WEAKNESS PATTERN (not the Lichess theme).
#
# Both pattern-driven paths below used to collapse to a binary: piece_safety,
# or else "Calculate the Reply". That mislabelled every other pattern --
# /training/pattern/opening_knowledge rendered "Let's Practise Calculate The
# Reply", which is not what the player asked to practise and not what the
# puzzles are. Same failure that sent a player with 144 clock losses to
# calculation puzzles; this is the other half of it.
#
# Unknown patterns fall back to DEFAULT_COACHING, which is generic but true,
# rather than to a specific claim that happens to be wrong.
PATTERN_COACHING = {
    "piece_safety": {
        "lesson": "Piece Safety",
        "what_to_look_for": "Scan every one of your pieces: attacked, defended, or able to move.",
        "why_this_matters": "The same piece-safety habit showed up in your games.",
    },
    "hanging_piece": {
        "lesson": "Piece Safety",
        "what_to_look_for": "Before you commit, check whether any piece of yours is undefended.",
        "why_this_matters": "You have been leaving pieces where they can simply be taken.",
    },
    "opening_knowledge": {
        "lesson": "Opening Choices",
        "what_to_look_for": "Ask what the move does for your development, your centre, and your king.",
        "why_this_matters": "These positions come from the openings you actually play.",
    },
    "king_safety": {
        "lesson": "King Safety",
        "what_to_look_for": "Count the squares your king can use, and who is aiming at them.",
        "why_this_matters": "Your games show positions where the king was left exposed.",
    },
    "missed_tactic": {
        "lesson": "Spotting Tactics",
        "what_to_look_for": "Check every capture and check before you choose a quiet move.",
        "why_this_matters": "There was a tactic available in your games that went unplayed.",
    },
    "tactical_oversight": {
        "lesson": "Seeing Their Reply",
        "what_to_look_for": "After your move, what is their strongest answer?",
        "why_this_matters": "These positions punish a move that only looks one step ahead.",
    },
    "threat_awareness": {
        "lesson": "Their Threat First",
        "what_to_look_for": "Before your own plan, name what their last move attacked.",
        "why_this_matters": "Your games show threats that were answered too late.",
    },
    "calculation_depth": {
        "lesson": "Calculate the Reply",
        "what_to_look_for": "Choose a move, then calculate their strongest reply before you commit.",
        "why_this_matters": "This real-game position asks you to calculate one safe continuation.",
    },
    "endgame_technique": {
        "lesson": "Endgame Technique",
        "what_to_look_for": "An active king and passed pawns decide these positions.",
        "why_this_matters": "You have had winning endgames that slipped.",
    },
    "pawn_structure": {
        "lesson": "Pawn Structure",
        "what_to_look_for": "Which pawns can never be defended by another pawn?",
        "why_this_matters": "These structures came out of your own games.",
    },
    "piece_activity": {
        "lesson": "Active Pieces",
        "what_to_look_for": "Find the piece doing the least, and give it something to do.",
        "why_this_matters": "Your games show pieces left out of play.",
    },
    "forced_mate": {
        "lesson": "Finish the Game",
        "what_to_look_for": "Look at every check first, and ask which one the king cannot answer.",
        "why_this_matters": "You had a checkmate here in a real game and played something else.",
    },
    "punish_blunders": {
        "lesson": "Punishing Mistakes",
        "what_to_look_for": "They just erred. Find the move that makes them pay.",
        "why_this_matters": "These are chances your games offered and did not take.",
    },
}


# Default coaching for themes without specific context
DEFAULT_COACHING = {
    "lesson": "Tactical Training",
    "what_to_look_for": "Look for forcing moves: checks, captures, threats.",
    "why_this_matters": "Regular puzzle practice builds pattern recognition."
}


# Map the weakness names used in the UI / decay model to the `pattern_type`
# tags stored on `community_training_positions` (the big V5-extracted pool,
# ~3.7k positions at time of writing). Prior loader queried `community_puzzles`
# which only held ~100 positions — a 30x smaller parallel pool.
WEAKNESS_TO_PATTERN_TYPES = {
    "calculation_depth":  ["calculation_depth", "short_calculation"],
    "tactical_oversight": ["tactical_miss", "fork", "pin", "skewer", "discovered_attack"],
    "missed_tactic":      ["fork", "pin", "skewer", "tactical_miss", "discovered_attack"],
    "piece_safety":       ["piece_safety", "hanging_piece", "trapped_piece"],
    "king_safety":        ["checkmate_pattern", "back_rank"],
    # Proven mates in this pool are filed under pattern_type "missed_tactic"
    # -- all 344 of them, counted 2026-10-13 on the live collection, 0 under
    # any mate-ish name. The pattern_type narrows the candidates; the proof
    # (verdict_serves_pattern) is what admits them.
    "forced_mate":        ["missed_tactic"],
    # These four all pointed at "positional", and community_training_positions
    # contains ZERO rows with pattern_type "positional" -- so every one of them
    # rendered an empty page. The extractor stores the literal pattern name
    # (293 rows are pattern_type "opening_knowledge"), so ask for that first
    # and keep "positional" as a legacy alias for anything older.
    "pawn_structure":     ["pawn_structure", "positional"],
    "piece_activity":     ["piece_activity", "positional"],
    "opening_knowledge":  ["opening_knowledge", "positional"],
    "endgame_technique":  ["endgame_technique", "positional"],
    "time_pressure":      ["tactical_miss", "hanging_piece"],
    # "time_collapse" intentionally has NO puzzle mapping. Losing on the
    # clock is not trained by solving positions; it is trained by the time
    # profile and a clock budget. An earlier alias to tactical_miss/
    # hanging_piece here made the page load unrelated puzzles under a
    # time-discipline banner. See docs/time_management_practice_scope.md.
}


class CoachingPuzzleService:
    """
    Service to fetch and present puzzles with coaching context.
    """
    
    def __init__(self, db):
        self.db = db
        # We'll cache some puzzles locally for speed
        self.puzzle_cache = {}
    
    async def get_prescribed_training(
        self,
        user_id: str,
        weakness_pattern: str,
        num_puzzles: int = 10,
        rating_range: tuple = (800, 1400),
        *,
        strong_openings: Optional[set] = None,
        player_style: Optional[Dict] = None,
        required_quality_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Get a set of puzzles prescribed for a specific weakness.
        
        Returns puzzles with coaching context explaining WHY each puzzle
        is relevant to the user's weakness.
        """
        # Map weakness to Lichess themes (still used for coaching-intro copy only)
        themes = WEAKNESS_TO_PUZZLE_THEMES.get(weakness_pattern, ["short"])

        # Product vision: training material comes from REAL games, not external
        # curated puzzles. Sources, in priority order:
        #   1. User's own mistakes (extracted from their analyzed games)
        #   2. Community positions — OTHER users' mistakes matching this
        #      weakness, rating-filtered to the user's band
        # Both sources share a single `puzzle_id`/`position_id` format
        # (`{game_id}_m{move_number}`) so the solved-filter works uniformly.
        puzzles = []

        # Pre-fetch ids the user has already solved (any source). Reused by
        # both fetchers below so a solved puzzle never re-appears regardless
        # of which path surfaces it.
        solved_ids = await self._get_solved_ids(user_id)

        # Tactical-motif drills (fork/pin/skewer) route to the VERIFIED motif
        # source — own-game positions re-derived + engine-confirmed per puzzle,
        # then motif-tagged community puzzles. The generic cognitive_gap matcher
        # below can't recognize motif names (it keys off cognitive_gap, which is
        # never "fork"/"pin"/"skewer"), which is why these drills used to come
        # back empty. docs/motif_recognition_card_scope.md
        is_motif = weakness_pattern in ("fork", "pin", "skewer")

        # Source 1: user's own mistakes — cap at 40% of the session so other
        # sources still show up even when a user has many own-puzzles.
        exact_focus = required_quality_id == (
            "gap:piece_safety:destination_safety_exact"
        )
        own_limit = num_puzzles if exact_focus else max(2, (num_puzzles * 2) // 5)
        if is_motif:
            user_puzzles = await self._get_motif_puzzles_from_user_games(
                user_id, weakness_pattern, limit=own_limit, solved_ids=solved_ids
            )
        else:
            user_puzzles = await self._get_puzzles_from_user_games(
                user_id,
                weakness_pattern,
                limit=own_limit,
                solved_ids=solved_ids,
                required_quality_id=required_quality_id,
            )
        puzzles.extend(user_puzzles)

        # Source 2: community positions from other users' games — reserve
        # ~20% of the session for these. Same-rating-band peer mistakes
        # carry a social signal Lichess doesn't ("another 1200 missed
        # this") and connect users on the platform. When the community
        # pool is thin for this gap, unused slots cascade to Lichess
        # below — no wasted budget.
        community_limit = max(1, num_puzzles // 5)
        if is_motif:
            community_puzzles = await self._get_motif_community_puzzles(
                user_id, weakness_pattern, limit=community_limit, solved_ids=solved_ids
            )
        else:
            community_puzzles = await self._get_community_puzzles(
                user_id=user_id,
                weakness_pattern=weakness_pattern,
                rating_range=rating_range,
                limit=community_limit,
                solved_ids=solved_ids,
            )
            if required_quality_id:
                community_puzzles = [
                    puzzle for puzzle in community_puzzles
                    if ((puzzle.get("verified_admission") or {}).get("quality_id"))
                    == required_quality_id
                ]
        puzzles.extend(community_puzzles)

        # Source 3: Lichess puzzle DB — theme-matched, rating-banded,
        # 4M+ verified puzzles. Fills whatever own + community didn't
        # cover. Serves the bulk of the prescription.
        remaining = num_puzzles - len(puzzles)
        if remaining > 0 and not required_quality_id:
            lichess_puzzles = await self._get_lichess_puzzles(
                user_id=user_id,
                weakness_pattern=weakness_pattern,
                rating_range=rating_range,
                limit=remaining,
                solved_ids=solved_ids,
            )
            puzzles.extend(lichess_puzzles)

        # Add coaching context to each puzzle
        for puzzle in puzzles:
            puzzle["coaching"] = self._get_coaching_context(
                puzzle, weakness_pattern
            )

        # Enrich with personalization signals and social proof
        puzzles = self._enrich_puzzles(
            puzzles,
            weakness_pattern=weakness_pattern,
            strong_openings=strong_openings or set(),
            player_style=player_style or {},
        )

        # Difficulty ramp: obvious (big cp_loss) first, subtle last.
        # Beginners need confidence wins; advanced still benefits from ordering
        # since they'll solve the pattern recognition before the calculation.
        # Primary sort: solve_rate descending (widely-solved = well-understood = easier).
        # Secondary: cp_loss descending (obvious mistakes first within same solve rate).
        # Own puzzles (marked from_user_game=True) stay at top regardless —
        # they're the highest-priority training material.
        def _sort_key(p):
            from_own = 0 if p.get("from_user_game") else 1
            solve_rate = p.get("solve_rate") or 0.0
            cp_loss = p.get("cp_loss") or 0
            return (from_own, -solve_rate, -cp_loss)
        puzzles.sort(key=_sort_key)

        # Get the main theme coaching
        primary_theme = themes[0] if themes else "short"
        theme_coaching = THEME_COACHING_CONTEXT.get(primary_theme, DEFAULT_COACHING)
        if verified_puzzle_admission_enforced():
            # Report the theme the player actually asked for. This used to
            # collapse to piece_safety-or-calculation_depth, so
            # /training/pattern/opening_knowledge reported
            # theme=calculation_depth for weakness=opening_knowledge -- the
            # page then described itself as a different lesson entirely.
            verified_focus = (
                "piece_safety"
                if weakness_pattern in {"piece_safety", "hanging_piece"}
                else weakness_pattern
            )
            primary_theme = verified_focus
            # Label by what the player actually asked to practise. The old
            # binary called every non-piece-safety pattern "Calculate the
            # Reply", so /training/pattern/opening_knowledge announced the
            # wrong lesson.
            theme_coaching = dict(
                PATTERN_COACHING.get(weakness_pattern)
                or PATTERN_COACHING.get(verified_focus)
                or DEFAULT_COACHING
            )

        return {
            "weakness": weakness_pattern,
            "theme": primary_theme,
            "coaching_intro": theme_coaching,
            "puzzles": puzzles,
            "total": len(puzzles),
            # Empty-state hint for the frontend: if pool is thin, show import prompt
            "pool_thin": len(puzzles) < num_puzzles,
            "prescription": {
                "daily_goal": num_puzzles,
                "focus": theme_coaching["what_to_look_for"],
                "duration": "Do these puzzles daily for 1 week"
            }
        }

    async def get_idea_training(
        self,
        user_id: str,
        topic: str,
        idea: Dict[str, Any],
        num_puzzles: int = 10,
        rating_range: tuple = (800, 1400),
    ) -> Dict[str, Any]:
        """Puzzles for the one idea a student was just taught.

        `idea` is principle_library.puzzles_for(...). Same shape as
        get_prescribed_training, so the page needs to know nothing new.
        """
        solved_ids = await self._get_solved_ids(user_id)
        puzzles: List[Dict] = []
        own_limit = max(2, (num_puzzles * 2) // 5)
        for motif in idea.get("own") or ():
            if len(puzzles) < own_limit:
                puzzles.extend(await self.get_proven_motif_community_puzzles(
                    user_id, motif, own_limit - len(puzzles), solved_ids,
                    exclude_board_fens={p["fen"].split()[0] for p in puzzles}))
        # None at his own level: easier ones, or slightly harder, still teach it.
        for band in (rating_range, (0, rating_range[1] + IDEA_HARDER)):
            puzzles.extend(await self._get_lichess_puzzles(
                user_id=user_id, weakness_pattern=topic, rating_range=band,
                limit=num_puzzles - len(puzzles), solved_ids=solved_ids, idea=idea))
            if puzzles:
                break
        for puzzle in puzzles:
            puzzle["pattern_type"] = topic
            if idea.get("question"):
                puzzle["question"] = idea["question"]
            puzzle["coaching"] = {
                "lesson": idea.get("title"),
                "what_to_look_for": idea["say"],
                # Read above the board before he moves: the lesson's own words.
                "why_this_matters": idea["say"],
            }
        return {
            "weakness": topic,
            "theme": idea["principle_id"],
            "idea": idea["principle_id"],
            "coaching_intro": {
                "lesson": idea.get("title"),
                "what_to_look_for": idea["say"],
                "why_this_matters": idea["say"],
            },
            "puzzles": puzzles,
            "total": len(puzzles),
            "pool_thin": len(puzzles) < num_puzzles,
            "prescription": {
                "daily_goal": num_puzzles,
                "focus": idea["say"],
                "duration": "Do these puzzles daily for 1 week",
            },
        }

    def _enrich_puzzles(
        self,
        puzzles: List[Dict],
        *,
        weakness_pattern: str,
        strong_openings: set,
        player_style: Dict,
    ) -> List[Dict]:
        """Annotate each puzzle with personalization + social signals.

        Adds (in-place + returned):
          - `miss_rate_text`: "40% of players at your level miss this"
          - `miss_rate_pct`: 40 (integer percent)
          - `framing_hint`: UI tag like "strong_opening" / "style_match" / None
          - `framing_text`: human-readable intro line when a hint applies

        Does NOT filter anything — these signals only tune framing/display, not
        selection (that design choice was intentional per product discussion on
        2026-04-21).
        """
        from services.player_performance import is_strong_opening

        for p in puzzles:
            # Social signal: % of players who MISS this (1 - solve_rate)
            solve_rate = p.get("solve_rate")
            if solve_rate is not None:
                miss_pct = int(round((1.0 - float(solve_rate)) * 100))
                # Cap at plausible range for display
                miss_pct = max(5, min(95, miss_pct))
                p["miss_rate_pct"] = miss_pct
                p["miss_rate_text"] = f"{miss_pct}% of players at your level miss this"

            # Framing hint: puzzle from a strong opening → acknowledge the weapon
            opening_name = p.get("opening") or p.get("opening_name") or ""
            if opening_name and is_strong_opening(opening_name, strong_openings):
                p["framing_hint"] = "strong_opening"
                p["framing_text"] = f"You know the {opening_name} well — but look at this position. What broke?"
            # Style match: attacking player's tactical puzzle → validate their strength
            elif player_style.get("is_attacking") and weakness_pattern in (
                "missed_tactic", "tactical_oversight", "calculation_depth",
            ):
                p["framing_hint"] = "style_match"
                p["framing_text"] = "Playing to your strengths — but this one's tricky. Find the best move."
            elif player_style.get("is_positional") and weakness_pattern in (
                "piece_safety", "pawn_structure", "piece_activity",
            ):
                p["framing_hint"] = "style_match"
                p["framing_text"] = "Right in your wheelhouse. What's the strongest continuation?"

        return puzzles
    
    async def _get_solved_ids(self, user_id: str) -> set:
        """Puzzle ids the user has already solved correctly, across all sources.

        Reads `puzzle_attempts` — the collection the prescribed-training
        frontend writes on each correct solve (via /api/training/puzzle-attempt).
        """
        ids: set = set()
        try:
            async for a in self.db.puzzle_attempts.find(
                {"user_id": user_id, "correct": True},
                {"_id": 0, "puzzle_id": 1},
            ):
                pid = a.get("puzzle_id")
                if pid:
                    ids.add(pid)
        except Exception as e:
            logger.warning(f"solved-ids fetch failed for {user_id}: {e}")
        return ids

    async def _get_puzzles_from_user_games(
        self,
        user_id: str,
        weakness_pattern: str,
        limit: int = 3,
        solved_ids: Optional[set] = None,
        required_quality_id: Optional[str] = None,
    ) -> List[Dict]:
        """
        Create puzzles from user's OWN games where they made this type of mistake.

        This is the most powerful training - solving positions from your own games!
        """
        puzzles = []
        solved_ids = solved_ids if solved_ids is not None else await self._get_solved_ids(user_id)
        
        # Find games where user had this weakness
        games = await self.db.game_analyses.find({
            "user_id": user_id,
            "stockfish_analysis.move_evaluations": {
                "$elemMatch": {
                    "cp_loss": {"$gte": 100}  # Significant mistakes
                }
            }
        }).sort("analyzed_at", -1).limit(20).to_list(length=20)
        
        for game in games:
            source_game = await self.db.games.find_one(
                {"game_id": game.get("game_id"), "user_id": user_id},
                {"_id": 0},
            )
            if not source_game:
                continue
            sf = game.get("stockfish_analysis", {})
            for move in sf.get("move_evaluations", []):
                cp_loss = abs(move.get("cp_loss", 0))
                threat = move.get("threat", "")
                
                # Check if this move matches the weakness pattern
                if cp_loss >= 100 and self._move_matches_weakness(move, weakness_pattern):
                    verdict = build_imported_game_verdict(
                        game=source_game,
                        move_evaluation=move,
                        broad_category=move.get("cognitive_gap") or None,
                    )
                    if verdict.status == AdmissionStatus.QUARANTINE:
                        continue
                    if (
                        required_quality_id
                        and verdict.quality_id != required_quality_id
                    ):
                        continue
                    if not _verdict_matches_requested(verdict, weakness_pattern):
                        continue
                    verified_pattern = _verified_pattern_from_verdict(verdict)
                    # Stable id — same format as community_training_positions
                    # so the solved-filter works across both puzzle sources.
                    move_number = move.get("move_number")
                    puzzle_id = f"{game.get('game_id')}_m{move_number}" if move_number else None
                    if puzzle_id and puzzle_id in solved_ids:
                        continue

                    # Get UCI moves for arrows
                    your_move_uci = move.get("move_uci", "")
                    best_move_san = move.get("best_move_san") or move.get("best_move", "")
                    best_move_uci = ""
                    
                    # Try to convert best move SAN to UCI
                    try:
                        import chess
                        fen = move.get("fen_before")
                        if fen and best_move_san:
                            board = chess.Board(fen)
                            chess_move = board.parse_san(best_move_san)
                            best_move_uci = chess_move.uci()
                    except Exception as e:
                        logger.warning(f"Could not convert {best_move_san} to UCI: {e}")
                    
                    # Provenance line — shown BEFORE the user solves, so it must
                    # NOT reveal the solution (which it previously did — "but
                    # Bxe4 was better" was a blatant spoiler). Instead: name
                    # the source game and hint that a better move existed,
                    # without naming it. The solution + your-move comparison
                    # lives in the post-solve feedback panel.
                    prefix = (
                        f"From your own game — move {move_number}"
                        if move_number
                        else "From your own game"
                    )
                    context_line = (
                        f"{prefix}, you had a sharper move available than the one you played."
                    )

                    puzzle = {
                        "puzzle_id": puzzle_id,
                        "source": "your_game",
                        "from_user_game": True,
                        "game_id": game.get("game_id"),
                        "fen": move.get("fen_before"),
                        "solution": [best_move_uci] if best_move_uci else [best_move_san],
                        "solution_san": best_move_san,
                        "your_move": move.get("move"),
                        "your_move_uci": your_move_uci,
                        # How long the game move took; the coach compares it,
                        # in words, with today's think (training scope 2026-11-17).
                        "your_move_seconds": move.get("time_spent_seconds"),
                        "cp_loss": cp_loss,
                        "move_number": move_number,
                        "rating": None,  # From your game, not rated
                        "themes": [verified_pattern],
                        "pattern_type": verified_pattern,
                        "verified_admission": verdict.to_document(),
                        "context": context_line,
                    }
                    puzzles.append(puzzle)
                    
                    if len(puzzles) >= limit:
                        break
            
            if len(puzzles) >= limit:
                break
        
        return puzzles
    
    async def _get_motif_puzzles_from_user_games(
        self,
        user_id: str,
        motif: str,
        limit: int = 4,
        solved_ids: Optional[set] = None,
    ) -> List[Dict]:
        """Own-game drills for a tactical MOTIF (fork/pin/skewer), with a PER-PUZZLE
        engine verifier: a position counts only if the user blundered (cp_loss >= 100)
        AND the opponent's best reply genuinely creates that motif against them — checked
        live with the same verified detectors used everywhere (multi_target / aligned
        geometry). Solution = the move that AVOIDS it. This is the source the broken
        prescribed pipeline should have used. docs/motif_recognition_card_scope.md"""
        import chess
        from services.motif_profile_service import _move_motifs
        if verified_puzzle_admission_enforced():
            # Motif rows re-enter after each motif has an independent proof
            # family and authorization; until then they remain generic drills.
            return []
        puzzles = []
        solved_ids = solved_ids if solved_ids is not None else await self._get_solved_ids(user_id)
        games = await self.db.game_analyses.find({
            "user_id": user_id,
            "stockfish_analysis.move_evaluations": {"$elemMatch": {"cp_loss": {"$gte": 100}}},
        }).sort("analyzed_at", -1).limit(60).to_list(length=60)

        for game in games:
            sf = game.get("stockfish_analysis", {})
            for mv in sf.get("move_evaluations", []):
                if mv.get("is_opponent_move"):
                    continue
                cp_loss = abs(mv.get("cp_loss", 0) or 0)
                if cp_loss < 100:
                    continue
                fen_before = mv.get("fen_before")
                fen_after = mv.get("fen_after")
                pv = mv.get("pv_after_played") or []
                if not (fen_before and fen_after and pv):
                    continue
                # PER-PUZZLE VERIFY: opponent's reply must actually create this motif.
                if motif not in _move_motifs(fen_after, pv[0], [], False):
                    continue
                move_number = mv.get("move_number")
                puzzle_id = f"{game.get('game_id')}_m{move_number}" if move_number else None
                if puzzle_id and puzzle_id in solved_ids:
                    continue
                best_move_san = mv.get("best_move", "")
                best_move_uci = ""
                try:
                    b = chess.Board(fen_before)
                    if best_move_san:
                        best_move_uci = b.parse_san(best_move_san).uci()
                except Exception:
                    pass
                puzzles.append({
                    "puzzle_id": puzzle_id,
                    "source": "your_game",
                    "from_user_game": True,
                    "game_id": game.get("game_id"),
                    "fen": fen_before,
                    "solution": [best_move_uci] if best_move_uci else [best_move_san],
                    "solution_san": best_move_san,
                    "your_move": mv.get("move"),
                    "your_move_uci": mv.get("move_uci", ""),
                    "cp_loss": cp_loss,
                    "move_number": move_number,
                    "rating": None,
                    "themes": [motif],
                    "motif": motif,
                    "context": (
                        f"From your own game — move {move_number}: you ran into a {motif}. "
                        f"Find the move that avoids it."
                        if move_number else
                        f"From your own game: you ran into a {motif}. Find the move that avoids it."
                    ),
                })
                if len(puzzles) >= limit:
                    return puzzles
        return puzzles

    async def _get_motif_community_puzzles(
        self, user_id: str, motif: str, limit: int, solved_ids: set,
    ) -> List[Dict]:
        """Community puzzles already motif-tagged at extraction (position_allows_motif,
        the same verified detector). Other users' games — the social-proof source."""
        import chess
        if verified_puzzle_admission_enforced():
            return []
        out = []
        cursor = self.db.community_puzzles.find(
            {"motif": motif, "shared_by": {"$ne": user_id}},
            {"_id": 0, "fen": 1, "best_move_san": 1, "game_id": 1, "move_number": 1},
        ).limit(limit * 2)
        async for p in cursor:
            pid = (f"{p.get('game_id')}_m{p.get('move_number')}"
                   if p.get("game_id") and p.get("move_number") else None)
            if pid and pid in (solved_ids or set()):
                continue
            fen = p.get("fen"); san = p.get("best_move_san")
            if not (fen and san):
                continue
            uci = ""
            try:
                uci = chess.Board(fen).parse_san(san).uci()
            except Exception:
                pass
            out.append({
                "puzzle_id": pid, "source": "community", "from_user_game": False,
                "fen": fen, "solution": [uci] if uci else [san], "solution_san": san,
                "rating": None, "themes": [motif], "motif": motif,
                "context": f"Another player ran into a {motif} here. Find the move that avoids it.",
            })
            if len(out) >= limit:
                break
        return out

    async def get_proven_motif_community_puzzles(
        self,
        user_id: str,
        motif: str,
        limit: int,
        solved_ids: set,
        exclude_board_fens: Optional[set] = None,
    ) -> List[Dict]:
        """Community positions whose stored verdict PROVES this motif.

        The `motif` tag on community_puzzles is not proof: on 2026-12-07 2,771
        rows were tagged skewer and 131 carried a skewer proof. A row counts
        here only when `verified_admission.detector_id` is `shape:<motif>` (any
        `shape:*_fork` for fork), verified by an independent replay of the ray
        and the material it wins. Each row is then resolved exactly as the
        grader will resolve it, and kept only when the rebuild still names the
        same detector -- so every served id grades, and the label is still
        true at answer time.

        Solved positions are skipped under every id they can be recorded by:
        the row id, and the `{game_id}_m{move}` id of the same position.
        Own-game rows come first.
        """
        if limit <= 0:
            return []
        import chess
        from services.verified_puzzle_runtime import resolve_verified_puzzle

        def _detector_matches(detector_id: Any) -> bool:
            detector_id = str(detector_id or "")
            if motif == "fork":
                return detector_id.startswith("shape:") and detector_id.endswith("fork")
            return detector_id == f"shape:{motif}"

        detector_query: Any = (
            {"$regex": r"^shape:[a-z_]*fork$"} if motif == "fork" else f"shape:{motif}"
        )
        query = {
            "verified_admission.detector_id": detector_query,
            "verified_admission.status": {"$in": ["broad", "specific"]},
            "approved": {"$ne": False},
        }
        projection = {
            "fen": 1, "position_id": 1, "source_user_id": 1, "shared_by": 1,
            "source_game_id": 1, "move_number": 1, "source_user_rating": 1,
        }
        seen = set(exclude_board_fens or ())
        candidates: List[Dict] = []
        for collection in ("community_training_positions", "community_puzzles"):
            try:
                cursor = self.db[collection].find(query, projection).limit(limit * 8)
                async for row in cursor:
                    row_id = row.get("position_id") or str(row.get("_id") or "")
                    position_id = (
                        f"{row.get('source_game_id')}_m{row.get('move_number')}"
                        if row.get("source_game_id") and row.get("move_number") is not None
                        else None
                    )
                    if not row_id or row_id in solved_ids or (
                        position_id and position_id in solved_ids
                    ):
                        continue
                    try:
                        board_fen = chess.Board(str(row.get("fen") or "")).board_fen()
                    except ValueError:
                        continue
                    if board_fen in seen:
                        continue
                    seen.add(board_fen)
                    owner = row.get("source_user_id") or row.get("shared_by")
                    candidates.append({
                        "row_id": row_id,
                        "own": owner == user_id,
                        "rating": row.get("source_user_rating"),
                    })
            except Exception as e:
                logger.warning(f"proven {motif} fetch from {collection} failed: {e}")

        candidates.sort(key=lambda c: 0 if c["own"] else 1)
        out: List[Dict] = []
        for candidate in candidates:
            resolved = await resolve_verified_puzzle(
                self.db, candidate["row_id"], user_id=user_id
            )
            verdict = (resolved or {}).get("verified_admission") or {}
            if not resolved or not _detector_matches(verdict.get("detector_id")):
                continue
            try:
                board = chess.Board(str(resolved.get("fen") or ""))
                solution = str(resolved.get("best_move_san") or "")
                if not solution and resolved.get("best_move_uci"):
                    solution = board.san(chess.Move.from_uci(str(resolved["best_move_uci"])))
            except (TypeError, ValueError, AssertionError):
                continue
            if not solution:
                continue
            out.append({
                "puzzle_id": candidate["row_id"],
                "source": "your_game" if candidate["own"] else "community",
                "from_user_game": candidate["own"],
                "position_fen": board.fen(),
                "fen": board.fen(),
                "solution_san": solution,
                "rating": candidate["rating"],
                "motif": motif,
                "themes": [motif],
                "context": (
                    "From one of your own games."
                    if candidate["own"]
                    else "From another player's game."
                ),
                # The accepted answers are the moves the proof replayed, so
                # the question asks for exactly that and nothing wider.
                "question": f"There is a {motif} here. Find it.",
            })
            if len(out) >= limit:
                break
        return out

    async def _get_community_puzzles(
        self,
        user_id: str,
        weakness_pattern: str,
        rating_range: tuple,
        limit: int,
        solved_ids: Optional[set] = None,
    ) -> List[Dict]:
        """Fetch positions extracted from OTHER users' games matching this weakness.

        Reads `community_training_positions` — the V5-decryption-driven pool
        (~3.7k rows in prod). Filters:
          - `source_user_id != user_id`
          - `pattern_type` ∈ mapped types for this weakness
          - `source_user_rating` within ±200 of the user's rating; widens to
            the full pool if the narrow band is thin
          - already-solved `position_id`s excluded
        """
        if limit <= 0:
            return []
        solved_ids = solved_ids if solved_ids is not None else await self._get_solved_ids(user_id)

        pattern_types = WEAKNESS_TO_PATTERN_TYPES.get(weakness_pattern, [weakness_pattern])
        user_rating = int((rating_range[0] + rating_range[1]) / 2) if rating_range and len(rating_range) == 2 else 1200
        narrow_low, narrow_high = user_rating - 200, user_rating + 200

        base_query = {
            "source_user_id": {"$ne": user_id},
            "pattern_type": {"$in": pattern_types},
        }
        if solved_ids:
            base_query["position_id"] = {"$nin": list(solved_ids)}

        collected: List[Dict] = []
        seen_ids: set = set()

        async def _collect(query: Dict, remaining: int) -> None:
            if remaining <= 0:
                return
            try:
                cursor = self.db.community_training_positions.find(
                    query, {"_id": 0}
                ).sort("solve_rate", -1).limit(remaining * 2)
                async for p in cursor:
                    pid = p.get("position_id")
                    if not pid or pid in seen_ids:
                        continue
                    if p.get("approved") is False:
                        continue
                    if not verdict_serves_pattern(p, weakness_pattern):
                        continue
                    seen_ids.add(pid)
                    collected.append(p)
                    if len(collected) >= limit:
                        return
            except Exception as e:
                logger.warning(f"community positions fetch failed: {e}")

        # Pass 1: rating-banded match
        narrow_query = dict(base_query)
        narrow_query["source_user_rating"] = {"$gte": narrow_low, "$lte": narrow_high}
        await _collect(narrow_query, limit - len(collected))

        # Pass 2: widen — drop the rating band if we came up short
        if len(collected) < limit:
            await _collect(base_query, limit - len(collected))

        # Normalize to the puzzle shape the frontend expects.
        return [self._normalize_community_position(p, weakness_pattern) for p in collected[:limit]]

    @staticmethod
    def _normalize_community_position(p: Dict, weakness_pattern: str) -> Dict:
        """Map a `community_training_positions` row → the frontend puzzle shape."""
        best_uci = p.get("best_move_uci") or ""
        best_san = p.get("best_move_san") or ""
        source_rating = p.get("source_user_rating")
        context = (
            f"From a {source_rating}-rated player's game — find the best move."
            if source_rating
            else "From another player's game — find the best move."
        )
        verified_pattern = p.get("pattern_type") or "calculation_depth"
        return {
            "puzzle_id": p.get("position_id"),
            "source": "community",
            "fen": p.get("fen"),
            "solution": [best_uci] if best_uci else [best_san],
            "solution_san": best_san,
            "your_move": p.get("user_move_san"),
            "your_move_uci": p.get("user_move_uci"),
            "cp_loss": p.get("cp_loss"),
            "move_number": p.get("move_number"),
            "rating": source_rating,
            "opening": p.get("opening_name") or "",
            "solve_rate": p.get("solve_rate"),
            "themes": [verified_pattern],
            "context": context,
            "pattern_type": verified_pattern,
            "moment_tag": p.get("moment_tag"),
            "verified_admission": p.get("verified_admission"),
        }

    async def _get_lichess_puzzles(
        self,
        user_id: str,
        weakness_pattern: str,
        rating_range: tuple,
        limit: int,
        solved_ids: Optional[set] = None,
        idea: Optional[Dict] = None,
    ) -> List[Dict]:
        """Fetch theme-matched Lichess puzzles from `lichess_puzzles`.

        `idea` (principle_library.puzzles_for) narrows them to the one idea a
        lesson taught.

        Lichess stores each puzzle with `fen` (the position before the
        opponent's setup move), `moves` (UCI list — first move is the
        opponent's, the rest are the user's solution). We advance the
        board by the opponent's move so the returned `fen` is the
        position the user actually solves from.

        Filters: themes ∈ mapped themes, rating within ±200 of user's
        band, popularity ordered, already-solved puzzles excluded.
        """
        if limit <= 0:
            return []
        # Source 3 serves the PRACTICE tier for every mapped pattern.
        #
        # This used to read `if enforced and pattern != "calculation_depth":
        # return []`, which switched 4.1M puzzles off for 11 of the 12
        # patterns -- leaving them to calculation_depth, already the
        # best-supplied pattern in the system, while the thin ones got
        # nothing. Measured before the change: opening_knowledge, piece_safety,
        # missed_tactic, king_safety and endgame_technique each got 0 from
        # Lichess; each gets 10 after.
        #
        # The verified-evidence guarantee is NOT weakened, because it does not
        # live here. get_prescribed_training only reaches this source when
        # `required_quality_id` is unset, so anything claiming verified mastery
        # or Phase 8 transfer never sees a Lichess puzzle. That matters: a
        # Lichess position is not from the player's games and must never count
        # as proof they fixed THEIR weakness. Every row is tagged
        # `source: "lichess"` so downstream readers can tell.
        #
        # And a Lichess puzzle is not an unverified CLAIM -- it is a position
        # with a known solution. The claim risk is in the coaching prose around
        # it, which is generated separately and still goes through the caption
        # layer.
        # ONE source of truth for which themes a topic may practise on.
        # services/topic_practice_themes.py picked its lists by asking what the
        # solver actually practises when they find the move -- which is why
        # king_safety there is defensiveMove/exposedKing and NOT kingsideAttack
        # or backRankMate, where the solver DELIVERS the attack instead of
        # defending one. Where that module has no opinion on a topic, the older
        # mapping in this file still applies.
        from services.topic_practice_themes import (
            question_for_themes as _question_for_themes,
            themes_for as _practice_themes_for,
        )

        themes = list((idea or {}).get("themes") or ()) or list(
            _practice_themes_for(weakness_pattern)) or (
            WEAKNESS_TO_PUZZLE_THEMES.get(weakness_pattern)
        )
        if not themes:
            return []

        solved_ids = solved_ids if solved_ids is not None else await self._get_solved_ids(user_id)
        # Solved Lichess ids arrive in two spellings: `lichess_<id>` from this
        # page and `lichess_puzzles:<id>` from the theme surface. The second
        # used to strip to `puzzles:<id>`, which matches nothing, so a puzzle
        # solved there could come back here.
        already_solved_lichess = set()
        for sid in solved_ids:
            if not isinstance(sid, str):
                continue
            if sid.startswith("lichess_puzzles:"):
                already_solved_lichess.add(sid.split(":", 1)[1])
            elif sid.startswith("lichess_"):
                already_solved_lichess.add(sid[len("lichess_"):])

        rating_low, rating_high = rating_range if rating_range and len(rating_range) == 2 else (600, 2200)

        query = {
            "themes": {"$in": themes},
            "rating": {"$gte": rating_low, "$lte": rating_high},
        }
        if already_solved_lichess:
            query["puzzle_id"] = {"$nin": list(already_solved_lichess)}

        if idea:
            query["themes"] = idea_themes(idea)

        # Pull a few extra to handle edge cases (illegal-move puzzles,
        # parse failures). Cap pull at limit*3 so we don't churn the DB.
        # More for an idea: its first move has to show the idea too.
        pull_n = limit * 12 if idea else max(limit * 3, limit + 5)
        try:
            cursor = self.db.lichess_puzzles.find(
                query, {"_id": 0}
            ).sort("popularity", -1).limit(pull_n)
        except Exception as e:
            logger.warning(f"lichess_puzzles fetch failed: {e}")
            return []

        import chess
        out: List[Dict] = []
        async for p in cursor:
            try:
                fen = p.get("fen", "")
                uci_moves = p.get("moves") or []
                if not fen or not uci_moves:
                    continue
                board = chess.Board(fen)
                opp = chess.Move.from_uci(uci_moves[0])
                if opp not in board.legal_moves:
                    continue
                board.push(opp)
                solution_moves = uci_moves[1:]
                if not solution_moves:
                    continue
                first_sol = chess.Move.from_uci(solution_moves[0])
                if first_sol not in board.legal_moves:
                    continue
                if idea and not move_shows_idea(
                        idea.get("first_move"), board, first_sol):
                    continue
                solution_san = board.san(first_sol)
                verify_board = board.copy()
                legal_line = True
                for raw_move in solution_moves:
                    line_move = chess.Move.from_uci(raw_move)
                    if line_move not in verify_board.legal_moves:
                        legal_line = False
                        break
                    verify_board.push(line_move)
                if not legal_line:
                    continue
                verdict = build_position_verdict(
                    source_kind="lichess_import",
                    source_ref=str(p.get("puzzle_id")),
                    move_evaluation={
                        "fen_before": board.fen(),
                        "move": first_sol.uci(),
                        "best_move_uci": first_sol.uci(),
                        "best_move_san": solution_san,
                        "pv_after_best": solution_moves[1:],
                    },
                    broad_category=None,
                )
                if verdict.status == AdmissionStatus.QUARANTINE:
                    continue

                # The row used to hardcode calculation_depth for BOTH fields,
                # whatever topic was asked for. _get_coaching_context reads
                # `pattern_type`, so a king_safety page announced itself as
                # "Calculate the Reply" over a defensive puzzle. Carry the
                # puzzle's real Lichess themes, and label the row with the
                # topic it is actually being served for.
                _row_themes = [str(t) for t in (p.get("themes") or ())]
                out.append({
                    "puzzle_id": f"lichess_{p['puzzle_id']}",
                    "source": "lichess",
                    "fen": board.fen(),
                    "solution": solution_moves,
                    "solution_san": solution_san,
                    "rating": p.get("rating"),
                    "themes": _row_themes,
                    "pattern_type": weakness_pattern or "calculation_depth",
                    # Asked from the THEME, never the topic: a defensiveMove
                    # puzzle promises only that the right move is defensive.
                    "question": _question_for_themes(_row_themes),
                    "verified_admission": verdict.to_document(),
                    "popularity": p.get("popularity"),
                    "opening": (p.get("opening_tags") or [None])[0] if p.get("opening_tags") else "",
                    "context": "Theme-matched from Lichess — find the best move.",
                    "game_url": p.get("game_url"),
                })
                if len(out) >= limit:
                    break
            except Exception as e:
                logger.debug(f"lichess puzzle parse failed for {p.get('puzzle_id')}: {e}")
                continue

        return out

    def _move_matches_weakness(self, move: Dict, weakness_pattern: str) -> bool:
        """Does this move's cognitive_gap match the target weakness?

        Uses the `cognitive_gap` tag written by `analysis_interpreter`
        (backfilled across all games). This is the canonical taxonomy —
        the same one used for pattern decay, training CTAs, and the
        coaching diagnosis map.

        Bug fix (2026-04-24): the previous version checked four legacy
        weakness names ("missed_threat", "poor_piece_safety",
        "tactical_blindness", "back_rank") and defaulted to `return True`
        — meaning for every canonical weakness (king_safety / opening_knowledge /
        tactical_oversight / etc.) EVERY critical move matched. Result:
        the same top puzzle was served for every weakness. Huge bug.
        """
        pattern = (weakness_pattern or "").lower().strip()
        move_gap = (move.get("cognitive_gap") or "").lower().strip()

        # forced_mate is the one request no cognitive_gap can answer. A
        # missed mate is tagged with the BROAD gap on purpose
        # (analysis_interpreter), and on the 358 proven mate rows in the live
        # pool that gap is `missed_tactic` or `tactical_oversight` -- neither
        # of which means "there was a mate here". So the prover answers it,
        # and `_verdict_matches_requested` still demands the full proof
        # before the position is served.
        if pattern == FORCED_MATE_PATTERN:
            return forced_mate_candidate(move)

        # Direct cognitive_gap match — the canonical path.
        if move_gap and move_gap == pattern:
            return True

        # Back-compat: callers still pass legacy names in a few places.
        # Map them to the canonical cognitive_gap before comparing.
        legacy_to_canonical = {
            "missed_threat":       "ignore_threat",
            "poor_piece_safety":   "piece_safety",
            "tactical_blindness":  "tactical_oversight",
            "failed_conversion":   "endgame_technique",
            "positional_drift":    "pawn_structure",
            "opening_inaccuracy":  "opening_knowledge",
            "calculation_error":   "calculation_depth",
            "material_blunder":    "piece_safety",
            "missed_fork":         "missed_tactic",
            "missed_pin":          "missed_tactic",
            "missed_discovery":    "missed_tactic",
            "back_rank":           "king_safety",
            "king_attack":         "king_safety",
            "hanging_piece":       "piece_safety",
        }
        mapped = legacy_to_canonical.get(pattern)
        if mapped and move_gap == mapped:
            return True

        # No match. Moves without a cognitive_gap tag (older analyses that
        # missed the backfill) do not match ANY specific weakness — they
        # fall through to community puzzles instead of being mis-served.
        return False
    
    
    def _get_coaching_context(self, puzzle: Dict, weakness_pattern: str) -> Dict:
        """
        Add coaching context to a puzzle.
        
        This is what makes it COACHING, not just puzzles.
        """
        verdict = puzzle.get("verified_admission") or {}
        if verdict.get("admission_version") == ADMISSION_VERSION:
            pattern = puzzle.get("pattern_type") or "calculation_depth"
            own_game = puzzle.get("source") == "your_game"
            move_number = puzzle.get("move_number")
            if (
                verdict.get("concept_id")
                == "piece_safety.destination_safety_exact"
            ):
                coaching = {
                    "lesson": "Piece Safety",
                    "question": (
                        "Before you play a move, can the opponent take the piece "
                        "on its new square?"
                    ),
                    "what_to_look_for": (
                        "Check the square where your piece lands, even when your "
                        "move gives check."
                    ),
                    "why_this_matters": (
                        "This position was selected because the original move "
                        "placed a piece on a square where it could be won."
                    ),
                    # The page asks the landing-square check after a drop
                    # (/training/landing-check). verified_admission is
                    # redacted from the payload, so the page needs this flag.
                    "landing_check": True,
                }
            elif pattern == "piece_safety":
                coaching = {
                    "lesson": "Piece Safety",
                    "what_to_look_for": "Scan every one of your pieces: attacked, defended, or able to move.",
                    "why_this_matters": (
                        "Your coach selected this because the same piece-safety habit appeared in your games."
                        if own_game
                        else "This position trains the same piece-safety habit your coach is watching."
                    ),
                }
            else:
                coaching = dict(
                    PATTERN_COACHING.get(pattern) or DEFAULT_COACHING
                )
            problem = (
                _destination_safety_problem(puzzle.get("fen"), verdict)
                if own_game and verdict.get("concept_id") == "piece_safety.destination_safety_exact"
                else None
            )
            if problem:
                # 2026-11-16, Mohit: "it should tell what move is the problem,
                # from this position how do you know piece safety". The game
                # move is not the answer (the grader accepts only the stored
                # better move), so naming it before the solve spoils nothing.
                coaching["personal_note"] = (
                    f"This is move {move_number} from your game." if move_number
                    else "This position is from your game."
                )
                coaching["why_this_matters"] = f"{problem['sentence']} Find a better move."
                coaching["problem_move_uci"] = problem["played_uci"]
                coaching["problem_reply_uci"] = problem["reply_uci"]
            elif own_game:
                coaching["personal_note"] = (
                    f"This is move {move_number} from your game. Solve it again without looking at the answer."
                    if move_number
                    else "This position is from your game. Solve it again without looking at the answer."
                )
            return coaching

        themes = puzzle.get("themes", [])
        
        # Get coaching for the primary theme
        for theme in themes:
            if theme in THEME_COACHING_CONTEXT:
                coaching = THEME_COACHING_CONTEXT[theme].copy()
                break
        else:
            coaching = DEFAULT_COACHING.copy()
        
        # Add puzzle-specific context
        if puzzle.get("source") == "your_game":
            coaching["personal_note"] = "This is from your game. Solve it again without looking at the answer."
            if puzzle.get("threat"):
                coaching["what_you_missed"] = f"You missed the threat: {puzzle.get('threat')}"
        
        return coaching
    
    async def _get_weakness_solve_rate(self, user_id: str, weakness_pattern: str) -> Dict:
        """Get solve rate for a specific weakness pattern."""
        pipeline = [
            {"$match": {"user_id": user_id, "weakness_pattern": weakness_pattern}},
            {"$group": {
                "_id": None,
                "total": {"$sum": 1},
                "solved": {"$sum": {"$cond": ["$solved", 1, 0]}},
                "avg_time": {"$avg": "$time_taken"}
            }}
        ]
        
        result = await self.db.puzzle_attempts.aggregate(pipeline).to_list(1)
        
        if result:
            r = result[0]
            return {
                "total_attempts": r["total"],
                "solved": r["solved"],
                "solve_rate": round(r["solved"] / r["total"] * 100, 1) if r["total"] > 0 else 0,
                "avg_time_seconds": round(r["avg_time"], 1) if r["avg_time"] else None
            }
        
        return {"total_attempts": 0, "solved": 0, "solve_rate": 0}
    
    async def get_weekly_training_plan(self, user_id: str) -> Dict:
        """
        Generate a weekly training plan based on user's top weaknesses.
        
        This is what a human coach does:
        "This week, focus on: piece safety (Mon-Wed) and forks (Thu-Sat)"
        """
        # Get user's top weaknesses from recent games
        # (We'd normally get this from the home-intelligence service)
        
        # For now, create a sample plan structure
        return {
            "week_of": datetime.utcnow().strftime("%Y-%m-%d"),
            "focus_areas": [
                {
                    "weakness": "missed_threat",
                    "days": ["Monday", "Tuesday", "Wednesday"],
                    "daily_puzzles": 5,
                    "theme": "defensiveMove"
                },
                {
                    "weakness": "tactical_blindness", 
                    "days": ["Thursday", "Friday", "Saturday"],
                    "daily_puzzles": 5,
                    "theme": "fork"
                }
            ],
            "rest_day": "Sunday",
            "goal": "Complete 30 puzzles this week with 70%+ accuracy"
        }
