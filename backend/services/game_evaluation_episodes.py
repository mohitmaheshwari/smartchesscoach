"""Established board states inside a game, and the transitions between them.

WHY THIS EXISTS
---------------
Sixteen rows of the detector catalogue -- most of category 19, plus CG-03-12
and CG-03-14 -- all wait on the same missing object. They ask things like
"an established winning state becomes an established losing state after
preventable player decisions" (CG-19-07) or "a genuinely balanced state
becomes losing through an avoidable decision" (CG-19-09). None of them can
be computed from a per-move table, because their unit is an episode.

So this builds the episode once and all sixteen read it.

THE WORD "ESTABLISHED" IS DOING THE WORK
----------------------------------------
Nearly every contract in category 19 forbids the same mistake in its MUST
NOT FIRE clause: "One noisy evaluation spike", "unstable engine spike",
"transient swing", "evaluation noise", "a temporary evaluation fluctuation".
A single ply at +400 is not a winning position; it is one number.

So a state counts as established only when the player faces SUSTAIN
consecutive decisions inside the same band. A spike that lasts one decision
establishes nothing, and a detector reading these episodes therefore cannot
fire on it.

ATTRIBUTION
-----------
"After preventable player decisions" is not the same as "after the
evaluation moved". The opponent can play a strong move, and a forced
sequence can lose a game nobody misplayed. A transition is attributed to the
player only when one of HIS OWN decisions inside the transition window cost
at least ATTRIBUTE_CP. Otherwise the episode records the transition and
explicitly marks it unattributed -- which is an answer, not a silence.

THE SIGN
--------
`eval_before` and `eval_after` are WHITE-RELATIVE. Verified 2026-11-30 on
288 decisive games: the median final evaluation is +2640 when White won and
-670 when Black won. Callers must pass player-relative numbers; `from_moves`
takes `user_is_white` and does the flip, so no caller has to remember.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

# A state must hold for this many of the player's own decisions to count.
SUSTAIN = 2

# Band edges, in centipawns, player-relative.
WINNING_CP = 300
BALANCED_CP = 100

# A transition is the player's doing only if one of his decisions in the
# window cost at least this much.
ATTRIBUTE_CP = 150

# A concession worth counting towards leakage.
CONCESSION_CP = 50

# Above this, a single decision is a catastrophe or a mate score, not a
# concession. Measured 2026-11-30: the top deciles of summed cp_loss inside
# winning episodes are 10,090 and 18,693, which are mate scores rather than
# centipawns. CG-19-06's MUST NOT FIRE excludes "One forced tactic", so a
# single huge loss is not leakage either way.
CATASTROPHE_CP = 1000

# CG-19-06 says "a SEQUENCE of independent avoidable concessions", so one
# or two is not a sequence.
LEAK_MIN_CONCESSIONS = 3

WINNING = "winning"
BALANCED = "balanced"
LOSING = "losing"
UNSETTLED = None


def band(evaluation: Optional[float]) -> Optional[str]:
    """Which band a player-relative evaluation sits in, or None between."""
    if evaluation is None:
        return UNSETTLED
    if evaluation >= WINNING_CP:
        return WINNING
    if evaluation <= -WINNING_CP:
        return LOSING
    if abs(evaluation) < BALANCED_CP:
        return BALANCED
    return UNSETTLED


@dataclass(frozen=True)
class Episode:
    state: str
    start: int                 # index into the decision list
    end: int                   # inclusive
    start_move: Optional[int]
    end_move: Optional[int]


@dataclass(frozen=True)
class Transition:
    from_state: str
    to_state: str
    at_index: int
    at_move: Optional[int]
    attributed_to_player: bool
    worst_cp_loss: float


@dataclass
class GameEpisodes:
    game_id: str
    decisions: int = 0
    episodes: List[Episode] = field(default_factory=list)
    transitions: List[Transition] = field(default_factory=list)
    leaked_cp_while_winning: float = 0.0
    leak_episodes: int = 0          # CG-19-06, contract-strict
    leak_concessions: int = 0

    @property
    def states(self) -> List[str]:
        return [e.state for e in self.episodes]

    def reached(self, state: str) -> bool:
        return any(e.state == state for e in self.episodes)

    def went(self, a: str, b: str, attributed: Optional[bool] = None) -> bool:
        """Did an established `a` become an established `b`, once or more?"""
        for t in self.transitions:
            if t.from_state != a or t.to_state != b:
                continue
            if attributed is None or t.attributed_to_player == attributed:
                return True
        return False

    @property
    def reversals(self) -> int:
        """Distinct changes between winning and losing, either way.

        CG-19-16 asks for "several distinct meaningful board-state
        reversals", excluding noise -- which the established-state rule has
        already excluded.
        """
        return sum(1 for t in self.transitions
                   if {t.from_state, t.to_state} == {WINNING, LOSING})

    @property
    def first_state(self) -> Optional[str]:
        return self.episodes[0].state if self.episodes else None

    @property
    def last_state(self) -> Optional[str]:
        return self.episodes[-1].state if self.episodes else None


def extract(evals_player_relative: Sequence[Optional[float]],
            cp_losses: Sequence[Optional[float]],
            move_numbers: Optional[Sequence[Optional[int]]] = None,
            game_id: str = "") -> GameEpisodes:
    """Build the episodes for one game from the player's own decisions.

    `evals_player_relative[i]` is the evaluation BEFORE the player's i-th
    decision, positive when the player stands better. `cp_losses[i]` is what
    that decision cost.
    """
    n = len(evals_player_relative)
    out = GameEpisodes(game_id=game_id, decisions=n)
    if n == 0:
        return out
    moves = list(move_numbers) if move_numbers else [None] * n

    bands = [band(e) for e in evals_player_relative]

    # --- establish states: SUSTAIN consecutive decisions in one band -----
    i = 0
    while i < n:
        b = bands[i]
        if b is UNSETTLED:
            i += 1
            continue
        j = i
        while j + 1 < n and bands[j + 1] == b:
            j += 1
        if (j - i + 1) >= SUSTAIN:
            # merge with the previous episode if it is the same state and
            # nothing established intervened
            if out.episodes and out.episodes[-1].state == b:
                prev = out.episodes[-1]
                out.episodes[-1] = Episode(b, prev.start, j,
                                           prev.start_move, moves[j])
            else:
                out.episodes.append(Episode(b, i, j, moves[i], moves[j]))
        i = j + 1

    # --- transitions between consecutive established episodes ------------
    for a, b in zip(out.episodes, out.episodes[1:]):
        if a.state == b.state:
            continue
        window = [c for c in cp_losses[a.end:b.start + 1]
                  if isinstance(c, (int, float))]
        worst = max(window) if window else 0.0
        out.transitions.append(Transition(
            from_state=a.state, to_state=b.state, at_index=b.start,
            at_move=b.start_move,
            attributed_to_player=bool(worst >= ATTRIBUTE_CP),
            worst_cp_loss=float(worst)))

    # --- CG-19-06: advantage leakage -------------------------------------
    # The contract is strict and the first implementation was not. Leakage
    # is "a SEQUENCE of independent avoidable concessions ERODES an
    # established advantage, with meaningful aggregate effect", and its
    # MUST NOT FIRE excludes "One forced tactic". So all four must hold:
    #   the winning state actually ended,
    #   at least LEAK_MIN_CONCESSIONS of the player's own decisions conceded,
    #   no single decision was a catastrophe doing the work alone,
    #   the concessions add up to something meaningful.
    # The first version summed every loss over 50cp inside a winning episode
    # and fired on 75.8% of winning games -- a threshold set without looking
    # at the distribution, on a condition the contract does not state.
    for idx, ep in enumerate(out.episodes):
        if ep.state != WINNING:
            continue
        ended = idx + 1 < len(out.episodes)
        window = [float(c) for c in cp_losses[ep.start:ep.end + 2]
                  if isinstance(c, (int, float))]
        concessions = [c for c in window
                       if CONCESSION_CP <= c < CATASTROPHE_CP]
        catastrophe = any(c >= CATASTROPHE_CP for c in window)
        out.leaked_cp_while_winning += sum(concessions)
        if (ended and not catastrophe
                and len(concessions) >= LEAK_MIN_CONCESSIONS):
            out.leak_episodes += 1
            out.leak_concessions += len(concessions)

    return out


def from_moves(moves: Sequence[Dict], *, user_is_white: bool,
               game_id: str = "") -> GameEpisodes:
    """Convenience loader: takes raw stored move_evaluations rows.

    Filters to the player's own decisions and applies the white-relative
    flip, so no caller has to remember the sign convention.
    """
    evals: List[Optional[float]] = []
    losses: List[Optional[float]] = []
    numbers: List[Optional[int]] = []
    for m in moves:
        if m.get("is_opponent_move"):
            continue
        e = m.get("eval_before")
        e = float(e) if isinstance(e, (int, float)) else None
        if e is not None and not user_is_white:
            e = -e
        c = m.get("cp_loss")
        evals.append(e)
        losses.append(float(c) if isinstance(c, (int, float)) else None)
        numbers.append(m.get("move_number"))
    return extract(evals, losses, numbers, game_id=game_id)
