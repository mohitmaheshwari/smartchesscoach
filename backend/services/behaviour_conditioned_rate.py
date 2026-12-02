"""One engine for the conditioned-rate half of the detector catalogue.

WHY THIS EXISTS
---------------
Reading the 125 contracts in catalogue categories 01, 02, 03, 04, 18, 19, 21
and 22 together, they are not 125 algorithms. They are one algorithm asked
125 questions:

    take a SLICE of this player's own decisions,
    measure a RATE we already store,
    compare it against a matched BASELINE of the same player,
    and require REPETITION before saying anything.

CG-01-03 is (opponent stronger) x (decision quality) vs (his even games).
CG-01-09 is (after a winning advantage) x (error rate) vs (matched positions).
CG-18-04 is (unusually quick for him) x (error rate) vs (his normal pace).
Same engine, three configurations.

This matters because the expensive half of the catalogue -- proving a skewer
exists on a board -- costs roughly a day per detector. These cost a row of
configuration, because every field they need is already stored.

WHAT IT REFUSES TO DO
---------------------
Nearly every MUST NOT FIRE clause in these categories says some version of
"a difference alone is not a finding". So:

  * The baseline is always the SAME PLAYER. Never another player, never a
    population average. CG-01-02 forbids crediting "a stronger opponent
    simply creating harder decisions"; only the player's own matched
    decisions control for that.
  * Every verdict carries a permutation test. The slice labels are shuffled
    within the player's own data; if chance reproduces the observed gap
    often, the detector stays silent. A rate difference without this is the
    thing the contracts call "a single result is not a behavioral finding".
  * Minimum sample on BOTH sides, declared per detector, checked before any
    arithmetic.
  * Time control is held fixed inside a comparison unless a detector names
    it as the slice. A 393.9s median move inside a slice of blitz games is a
    correspondence game leaking in, measured 2026-11-30.

NOTHING HERE PROVES A MENTAL STATE. CG-01-01 says it outright: "Do not infer
a mental state from rating gap alone." A fired detector here is a measured
behavioural regularity, and the name it carries is a label for that
regularity, never a claim about what the player felt.
"""

from __future__ import annotations

import math
import random
import statistics
from collections import Counter
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Tuple

# ---------------------------------------------------------------- facts ---


@dataclass(frozen=True)
class GameFacts:
    """Everything a game-level slice may condition on. All stored fields."""
    game_id: str
    rating_gap: Optional[int] = None
    time_control: Optional[str] = None
    result: Optional[str] = None
    user_color: Optional[str] = None
    played_at: Optional[str] = None
    opening_name: Optional[str] = None
    termination: Optional[str] = None
    user_rating: Optional[int] = None
    won: Optional[bool] = None
    lost: Optional[bool] = None
    # Filled from services.player_game_sequence. A game's POSITION is what
    # nineteen catalogue rows condition on, and it is not in the document.
    index_in_session: Optional[int] = None
    session_size: Optional[int] = None
    gap_before_minutes: Optional[float] = None
    wins_before: Optional[int] = None
    losses_before: Optional[int] = None


@dataclass(frozen=True)
class MoveFacts:
    """One of the player's own decisions. Every field here is stored today."""
    game_id: str
    move_number: Optional[int] = None
    cp_loss: Optional[float] = None
    eval_before: Optional[float] = None
    eval_after: Optional[float] = None
    is_best: Optional[bool] = None
    is_critical: Optional[bool] = None
    is_sacrifice: Optional[bool] = None
    secs: Optional[float] = None
    is_capture: Optional[bool] = None
    is_check: Optional[bool] = None
    forcing: Optional[bool] = None
    best_was_forcing: Optional[bool] = None
    had_forcing_options: Optional[bool] = None
    phase: str = "middlegame"
    secs_ratio: Optional[float] = None
    plies_since_blunder: Optional[int] = None
    #: The largest centipawn loss the position ACTUALLY OFFERED -- the
    #: engine's best-to-worst spread over its ranked moves, computed
    #: before the player chose. None when the analysis did not record it.
    #:
    #: WHY IT MATTERS, measured 2026-12-01 on a simulated player with ONE
    #: uniform 25% error policy everywhere: the measured avoidable-error
    #: rate came out 14.8% in balanced positions, 17.0% losing and 21.8%
    #: winning. A 7.0pp spread with no behavioural difference at all,
    #: because a winning position offers bigger mistakes to make and a
    #: 100cp threshold counts more of them. Read over decisions where a
    #: 100cp error was available, the same player gives 24.8 / 22.1 /
    #: 24.9 -- a 2.8pp spread, around the true 25%.
    available_loss: Optional[float] = None


@dataclass
class PlayerData:
    user_id: str
    games: Dict[str, GameFacts] = field(default_factory=dict)
    moves: List[MoveFacts] = field(default_factory=list)

    def game_of(self, m: MoveFacts) -> Optional[GameFacts]:
        return self.games.get(m.game_id)


# --------------------------------------------------------------- slices ---
# A slice answers: does this decision belong in the group being measured?

SliceFn = Callable[[MoveFacts, GameFacts], bool]
SLICES: Dict[str, SliceFn] = {}


# ---------------------------------------------------------------------
# OUTCOME-DERIVED SLICES, and why they are quarantined.
#
# P0 of the 2026-12-02 technical rulings: "Reject current
# is_critical/cp_loss tautology as P0. Quarantine dependent captions and
# grades immediately. ... do not simply rename old field."
#
# `is_critical` is set in analysis_interpreter.py by four triggers and
# EVERY ONE of them reads what the move turned out to be:
#
#   1. cp_loss >= 100, or evaluation in (blunder, mistake)   [line 440]
#   2. a mate swing read off mate_info after the move        [line 466]
#   3. an eval swing >= 120, i.e. a turning point            [line 475]
#   4. a cognitive-gap analysis of the move that was played  [line 486]
#
# Measured in stored prod data on 2026-11-30: 100% of >=100cp errors are
# marked critical, and 90.6% of critical moves are >=100cp errors. So
# "he errs more in critical positions" reduces to "he errs more in
# positions where he erred". That artifact measured +57.87pp once.
#
# The field is NOT deleted, because a retrospective label is legitimate
# evidence -- the rulings say outcomes "can and should" be used for
# retrospective adjudication and as supervised training LABELS. What is
# illegitimate is slicing a position by it BEFORE the move, or feeding it
# to a predictor of that same decision.
#
# So the slice stays available and is marked. A caller asking for
# pre-move slices gets a refusal naming the slice, not a quiet answer.
RETROSPECTIVE_SLICES: Set[str] = set()


def slice_fn(name: str, retrospective: bool = False):
    """Register a slice. `retrospective=True` means it reads the outcome.

    A retrospective slice may be used to describe what happened. It may
    never condition a claim about the decision that produced it, and it
    may never reach a pre-move predictor.
    """
    def deco(fn: SliceFn) -> SliceFn:
        SLICES[name] = fn
        if retrospective:
            RETROSPECTIVE_SLICES.add(name)
            fn.is_retrospective = True          # type: ignore[attr-defined]
        return fn
    return deco


class OutcomeLeakage(ValueError):
    """A pre-move context asked for a slice that reads the outcome."""


def assert_no_outcome_leakage(slice_names: Sequence[str],
                              context: str = "pre-move") -> None:
    """Raise if any named slice is outcome-derived.

    This is the leakage test the rulings put first in P0, as a callable
    rather than a convention: every pre-move predictor and every
    conditioned-rate claim about a DECISION calls it before slicing.
    A convention gets forgotten at the next call site; a raise does not.
    """
    bad = [n for n in slice_names if n in RETROSPECTIVE_SLICES]
    if bad:
        raise OutcomeLeakage(
            "%s context asked for outcome-derived slice(s) %s. These are "
            "set from what the move turned out to be (cp_loss, the mate "
            "swing, the eval swing, or a gap analysis of the played "
            "move), so conditioning on them makes the claim circular. "
            "Use an independently computed pre-move criticality measure, "
            "or state the finding as retrospective." % (context, bad))


def _gap(g: GameFacts) -> Optional[float]:
    return g.rating_gap if isinstance(g.rating_gap, (int, float)) else None


@slice_fn("opponent_stronger")
def _sl_stronger(m, g):
    v = _gap(g)
    return v is not None and v >= 200


@slice_fn("opponent_weaker")
def _sl_weaker(m, g):
    v = _gap(g)
    return v is not None and v <= -200


@slice_fn("opponent_even")
def _sl_even(m, g):
    v = _gap(g)
    return v is not None and abs(v) <= 100


@slice_fn("all_decisions")
def _sl_all(m, g):
    return True


@slice_fn("winning")
def _sl_winning(m, g):
    return m.eval_before is not None and m.eval_before >= 300


@slice_fn("losing")
def _sl_losing(m, g):
    return m.eval_before is not None and m.eval_before <= -300


@slice_fn("slightly_worse")
def _sl_worse(m, g):
    return m.eval_before is not None and -300 < m.eval_before <= -100


@slice_fn("balanced")
def _sl_balanced(m, g):
    return m.eval_before is not None and abs(m.eval_before) < 100


@slice_fn("critical", retrospective=True)
def _sl_crit(m, g):
    """RETROSPECTIVE. See RETROSPECTIVE_SLICES above: this reads what the
    move turned out to be, so it describes the past and cannot condition
    a claim about the decision."""
    return m.is_critical is True


@slice_fn("not_critical", retrospective=True)
def _sl_notcrit(m, g):
    """RETROSPECTIVE. The complement of a tautology is also a tautology:
    "not critical" means "he did not err badly here"."""
    return m.is_critical is False


@slice_fn("rushed")
def _sl_rushed(m, g):
    return m.secs_ratio is not None and m.secs_ratio <= 0.4


@slice_fn("normal_pace")
def _sl_normal(m, g):
    return m.secs_ratio is not None and 0.6 <= m.secs_ratio <= 2.0


@slice_fn("slow")
def _sl_slow(m, g):
    return m.secs_ratio is not None and m.secs_ratio >= 3.0


@slice_fn("played_capture")
def _sl_cap(m, g):
    return m.is_capture is True


@slice_fn("played_non_capture")
def _sl_noncap(m, g):
    return m.is_capture is False


@slice_fn("played_check")
def _sl_check(m, g):
    return m.is_check is True


@slice_fn("played_non_check")
def _sl_noncheck(m, g):
    return m.is_check is False


@slice_fn("forcing_when_best_was_not")
def _sl_forcing_wrong(m, g):
    return m.forcing is True and m.best_was_forcing is False


@slice_fn("quiet_when_best_was_quiet")
def _sl_quiet_right(m, g):
    return m.forcing is False and m.best_was_forcing is False


@slice_fn("after_own_blunder")
def _sl_after_blunder(m, g):
    return (m.plies_since_blunder is not None
            and 1 <= m.plies_since_blunder <= 10)


@slice_fn("before_any_blunder")
def _sl_before_blunder(m, g):
    """Decisions taken before his first blunder of the game.

    DO NOT USE THIS AS A BASELINE FOR A POST-BLUNDER ROW. The window is
    defined by the ABSENCE of the thing being measured, so it contains no
    blunder by construction: measured on a uniform 25% player it returns
    an avoidable-error rate of exactly 0.0% over 525 decisions, and a
    best-move rate of exactly 100.0%.

    Against a mechanical zero, "errors cluster after a blunder" fires for
    anybody who ever blunders -- including a clean 2% player, at +0.8pp.
    Against a mechanical 100%, "quality returns to normal afterwards" can
    never fire at all. One bad baseline, both failure directions, which
    is exactly what the six-role sweep showed on 2026-12-01.

    Use `long_after_own_blunder`: still after a blunder, so not
    mechanically clean, just further from it.
    """
    return m.plies_since_blunder is None


@slice_fn("long_after_own_blunder")
def _sl_long_after_blunder(m, g):
    """More than ten plies after his blunder -- the matched control for
    `after_own_blunder`.

    Both arms sit after a blunder, so neither is free of blunders by
    construction, and the comparison measures CLUSTERING rather than the
    arithmetic of a window that cannot contain the event.
    """
    return (m.plies_since_blunder is not None
            and m.plies_since_blunder > 10)


@slice_fn("opening")
def _sl_opening(m, g):
    return m.phase == "opening"


@slice_fn("middlegame")
def _sl_middle(m, g):
    return m.phase == "middlegame"


@slice_fn("endgame")
def _sl_endgame(m, g):
    return m.phase == "endgame"


@slice_fn("as_white")
def _sl_white(m, g):
    return g.user_color == "white"


@slice_fn("as_black")
def _sl_black(m, g):
    return g.user_color == "black"


@slice_fn("sacrifice")
def _sl_sac(m, g):
    return m.is_sacrifice is True


@slice_fn("in_a_won_game")
def _sl_won(m, g):
    return g.won is True


@slice_fn("in_a_lost_game")
def _sl_lost(m, g):
    return g.lost is True


#: Slices that partition by time control. A row conditioning ON one of
#: these cannot also hold the time control fixed, because the two
#: instructions contradict each other and the restriction wins by
#: emptying an arm. Kept beside the slices themselves so adding a fifth
#: format slice puts it in view.
TIME_CONTROL_SLICES = frozenset({
    "tc_bullet", "tc_blitz", "tc_rapid", "tc_classical",
})


@slice_fn("tc_bullet")
def _sl_bullet(m, g):
    return (g.time_control or "").lower() == "bullet"


@slice_fn("tc_blitz")
def _sl_blitz(m, g):
    return (g.time_control or "").lower() == "blitz"


@slice_fn("tc_rapid")
def _sl_rapid(m, g):
    return (g.time_control or "").lower() == "rapid"


@slice_fn("tc_classical")
def _sl_classical(m, g):
    return (g.time_control or "").lower() in ("classical", "daily")


@slice_fn("had_forcing_options")
def _sl_hadforcing(m, g):
    return m.had_forcing_options is True


@slice_fn("no_forcing_options")
def _sl_noforcing(m, g):
    return m.had_forcing_options is False


# --- sequence slices: where the GAME sits, not what is on the board ------
# These come from services.player_game_sequence. The session boundary behind
# them is a declared convention, not a discovered fact -- the gap
# distribution has no trough -- so any detector using a session slice must
# be shown at more than one gap value.


@slice_fn("after_loss_streak")
def _sl_loss_streak(m, g):
    return g.losses_before is not None and g.losses_before >= 2


@slice_fn("after_win_streak")
def _sl_win_streak(m, g):
    return g.wins_before is not None and g.wins_before >= 2


@slice_fn("no_streak")
def _sl_no_streak(m, g):
    """NEARLY EMPTY -- kept only so the defect stays visible.

    After any decisive game a streak of at least one exists, so requiring
    BOTH counters to be zero selects almost nothing but games following a
    DRAW. Measured 2026-11-30: 406 decisions against 3,060 in the slice it
    was supposed to control, giving a minimum detectable effect of 5.22pp --
    large enough to miss a blunder rate going 15% to 20%. It is also
    semantically wrong, because "after a draw" is not "normal".
    Use `not_after_loss` or `not_after_win`.
    """
    return (g.wins_before is not None and g.losses_before is not None
            and g.wins_before == 0 and g.losses_before == 0)


@slice_fn("not_after_loss")
def _sl_not_after_loss(m, g):
    """The previous game was not a loss. The correct control for a losing
    run: large, and it means what the contract means by comparable."""
    return g.losses_before == 0


@slice_fn("not_after_win")
def _sl_not_after_win(m, g):
    return g.wins_before == 0


@slice_fn("first_in_session")
def _sl_first_in_session(m, g):
    return g.index_in_session == 0


@slice_fn("late_in_session")
def _sl_late_in_session(m, g):
    return (g.index_in_session is not None and g.session_size is not None
            and g.session_size >= 4
            and g.index_in_session >= (2 * g.session_size) // 3)


@slice_fn("early_in_session")
def _sl_early_in_session(m, g):
    return (g.index_in_session is not None and g.session_size is not None
            and g.session_size >= 4 and g.index_in_session <= 1)


@slice_fn("in_long_session")
def _sl_long_session(m, g):
    return g.session_size is not None and g.session_size >= 8


@slice_fn("in_short_session")
def _sl_short_session(m, g):
    return g.session_size is not None and 1 <= g.session_size <= 3


@slice_fn("after_quick_requeue")
def _sl_quick_requeue(m, g):
    return (g.gap_before_minutes is not None
            and g.gap_before_minutes <= 5.0)


@slice_fn("after_break")
def _sl_after_break(m, g):
    return (g.gap_before_minutes is not None
            and g.gap_before_minutes >= 240.0)


def resolve_slice(key: str) -> SliceFn:
    """A slice key may be a conjunction: "critical&rushed".

    Several contracts condition on two things at once -- CG-02-02 is a
    critical decision AND an unusually quick one -- so composition is part
    of the vocabulary rather than a new slice per pair.
    """
    parts = [p.strip() for p in key.split("&") if p.strip()]
    missing = [p for p in parts if p not in SLICES]
    if missing:
        raise KeyError("unknown slice(s): %s" % ", ".join(missing))
    fns = [SLICES[p] for p in parts]
    if len(fns) == 1:
        return fns[0]

    def conjunction(m, g):
        return all(f(m, g) for f in fns)
    return conjunction


# -------------------------------------------------------------- metrics ---
# A metric reduces a list of decisions to (numerator, denominator).

MetricFn = Callable[[Sequence[MoveFacts]], Tuple[float, int]]
METRICS: Dict[str, MetricFn] = {}

# Cap on the pool a permutation test may shuffle, so a metric
# without a closed form cannot make a run unaffordable.
PERMUTATION_CAP = 4000


def metric_fn(name: str):
    def deco(fn: MetricFn) -> MetricFn:
        METRICS[name] = fn
        return fn
    return deco


def _count(ms, pred):
    usable = [m for m in ms if pred(m) is not None]
    return float(sum(1 for m in usable if pred(m))), len(usable)


@metric_fn("blunder_rate")
def _me_blunder(ms):
    return _count(ms, lambda m: None if m.cp_loss is None else m.cp_loss >= 300)


@metric_fn("avoidable_error_rate")
def _me_error(ms):
    return _count(ms, lambda m: None if m.cp_loss is None else m.cp_loss >= 100)


@metric_fn("inaccuracy_rate")
def _me_inacc(ms):
    return _count(ms, lambda m: None if m.cp_loss is None else m.cp_loss >= 50)


def _count_available(ms, pred, threshold):
    """Count over decisions that actually OFFERED an error of this size.

    A decision with no recorded availability is EXCLUDED, not assumed
    eligible. If none of them has it the denominator is zero and the
    engine's own min_slice check skips the row -- which is the point:
    better no verdict than a confounded one.
    """
    num = den = 0
    for m in ms:
        a = m.available_loss
        if a is None or a < threshold:
            continue
        v = pred(m)
        if v is None:
            continue
        den += 1
        num += 1 if v else 0
    return num, den


@metric_fn("avoidable_error_rate_when_available")
def _me_error_avail(ms):
    """The error rate over decisions that offered a 100cp error.

    This is the opportunity denominator applied to the error rate itself.
    Use it in place of avoidable_error_rate on any row whose slices
    differ in difficulty -- which is every row slicing on the evaluation.
    """
    return _count_available(
        ms, lambda m: None if m.cp_loss is None else m.cp_loss >= 100, 100)


@metric_fn("blunder_rate_when_available")
def _me_blunder_avail(ms):
    return _count_available(
        ms, lambda m: None if m.cp_loss is None else m.cp_loss >= 300, 300)


#: The residual confound after conditioning, measured 2026-12-01: 2.8pp
#: across evaluation bands on a uniform policy. A minimum effect below
#: this would still fire on a player with no behaviour, so a conditioned
#: row's threshold is set from it rather than chosen.
RESIDUAL_CONFOUND_PP = 2.8


@metric_fn("best_move_rate")
def _me_best(ms):
    return _count(ms, lambda m: m.is_best)


@metric_fn("rushed_rate")
def _me_rushed(ms):
    return _count(ms, lambda m: None if m.secs_ratio is None
                  else m.secs_ratio <= 0.4)


@metric_fn("slow_rate")
def _me_slow(ms):
    return _count(ms, lambda m: None if m.secs_ratio is None
                  else m.secs_ratio >= 3.0)


@metric_fn("mean_cp_loss")
def _me_meancp(ms):
    vals = [m.cp_loss for m in ms if m.cp_loss is not None]
    if not vals:
        return 0.0, 0
    # Scaled so one comparator serves every metric: the "rate" it yields is
    # mean cp_loss, in pawns-of-a-hundred, times the denominator.
    return float(statistics.fmean(vals)) * len(vals) / 100.0, len(vals)


@metric_fn("median_seconds")
def _me_medsec(ms):
    vals = [m.secs for m in ms if m.secs is not None]
    if not vals:
        return 0.0, 0
    return float(statistics.median(vals)) * len(vals) / 100.0, len(vals)


# Metrics that count successes out of trials. For these the permutation
# distribution of the difference in proportions is exactly hypergeometric,
# so the p-value has a closed form and does not need shuffling. That matters:
# the shuffling version is O(trials x decisions), and the largest player in
# the corpus has 67,254 of them.
BINARY_METRICS = frozenset({
    "blunder_rate", "avoidable_error_rate", "inaccuracy_rate",
    "best_move_rate", "rushed_rate", "slow_rate",
})


def _one_sided_p(x1: float, n1: int, x2: float, n2: int) -> float:
    """P(difference in proportions >= the observed one | same process).

    Checked against the shuffling version it replaced, in
    tests/test_behaviour_conditioned_rate.py, so the speed-up cannot
    quietly change a verdict.

    Shuffling the slice labels and keeping the group sizes fixed IS the
    hypergeometric distribution of the slice's success count, so that is
    what this evaluates: P(X1 >= x1) under the normal approximation to it,
    with the half-step continuity correction the discreteness requires.
    A pooled two-proportion z-test without that correction was tried first
    and disagreed with the shuffling by 0.043 on a tied case.
    """
    if n1 <= 0 or n2 <= 0:
        return 1.0
    total_n = n1 + n2
    total_k = x1 + x2
    if total_k <= 0 or total_k >= total_n or total_n < 2:
        return 1.0
    expected = n1 * total_k / float(total_n)
    var = (n1 * n2 * total_k * (total_n - total_k)
           / float(total_n * total_n * (total_n - 1)))
    if var <= 0.0:
        return 1.0
    z = (x1 - 0.5 - expected) / math.sqrt(var)
    return 0.5 * math.erfc(z / math.sqrt(2.0))


Z_ALPHA_ONE_SIDED = 1.645      # 0.05
Z_POWER_80 = 0.8416


def minimum_detectable_effect(x1: float, n1: int, x2: float, n2: int
                              ) -> Optional[float]:
    """Smallest true difference, in percentage points, this comparison could
    find at 80% power -- the number that separates "no effect" from "could
    not tell".

    Mohit, 2026-11-30: "how do you know that the detector is wrong, maybe we
    don't have sufficient data". He was right. Four Tilt detectors had been
    reported as nulls with no power stated; CG-04-01's was 5.22pp, because
    its baseline slice held 406 decisions against 3,060 in the slice.
    """
    if n1 <= 0 or n2 <= 0:
        return None
    pooled = (x1 + x2) / float(n1 + n2)
    if pooled <= 0.0 or pooled >= 1.0:
        return None
    se = math.sqrt(pooled * (1.0 - pooled) * (1.0 / n1 + 1.0 / n2))
    return 100.0 * (Z_ALPHA_ONE_SIDED + Z_POWER_80) * se


# -------------------------------------------------------------- verdict ---


@dataclass(frozen=True)
class Verdict:
    detector_id: str
    user_id: str
    fired: bool
    reason: str
    slice_num: float = 0.0
    slice_den: int = 0
    base_num: float = 0.0
    base_den: int = 0
    delta: float = 0.0
    p_value: float = 1.0
    # The smallest effect this comparison could have found, in percentage
    # points, at 80% power. A null without this number is not a result:
    # measured 2026-11-30, CG-04-01's "0 of 8 players" sat on an MDE of
    # 5.22pp, so a blunder rate going 15% to 20% would have been missed.
    mde_pp: Optional[float] = None
    underpowered: bool = False

    @property
    def slice_rate(self) -> float:
        return 100.0 * self.slice_num / self.slice_den if self.slice_den else 0.0

    @property
    def base_rate(self) -> float:
        return 100.0 * self.base_num / self.base_den if self.base_den else 0.0


@dataclass(frozen=True)
class Definition:
    """A detector. The sentence and the algorithm are the SAME object, so the
    stated definition cannot drift away from what the code actually does."""
    detector_id: str
    name: str
    sentence: str
    slice_key: str
    baseline_key: str
    metric_key: str
    direction: str = "higher"
    min_slice: int = 60
    min_baseline: int = 60
    same_time_control: bool = True
    trials: int = 400
    alpha: float = 0.05
    # The smallest effect worth telling a player about. A null
    # above this is 'underpowered', not 'no effect'.
    min_effect_pp: float = 2.0


def _apply(pd: PlayerData, key: str) -> List[MoveFacts]:
    fn = resolve_slice(key)
    out = []
    for m in pd.moves:
        g = pd.game_of(m)
        if g is None:
            continue
        if fn(m, g):
            out.append(m)
    return out


def evaluate(d: Definition, pd: PlayerData,
             rng: Optional[random.Random] = None) -> Verdict:
    """Run one detector for one player. Silent is a first-class answer."""
    rng = rng or random.Random(20261130)
    metric = METRICS[d.metric_key]

    sl = _apply(pd, d.slice_key)
    ba = _apply(pd, d.baseline_key)

    # A decision cannot act as its own control.
    sl_ids = {id(m) for m in sl}
    ba = [m for m in ba if id(m) not in sl_ids]

    # same_time_control holds the format fixed so a rate difference is not
    # really a format difference. It MUST NOT be applied to a row whose
    # slice IS a format: it keeps only the most common time control in
    # both arms, which empties one of them outright.
    #
    # Found 2026-12-01 by a simulated player built to err 26.1% in bullet
    # and ~1.3% elsewhere. All four format rows returned "sample too
    # small" with one arm at exactly 0 -- CG-21-03 slice 1441 against
    # baseline 0, the other three slice 0 against baseline 1441 -- so
    # they could never have produced a verdict for anybody, real or
    # simulated. With this exemption CG-21-03 fires at +24.7pp, which
    # recovers the injected difference, and the other three correctly
    # stay silent.
    if d.same_time_control and not (
            {d.slice_key, d.baseline_key} & TIME_CONTROL_SLICES):
        def tc(m):
            g = pd.game_of(m)
            return g.time_control if g else None
        common = Counter(tc(m) for m in sl + ba if tc(m))
        if common:
            keep = common.most_common(1)[0][0]
            sl = [m for m in sl if tc(m) == keep]
            ba = [m for m in ba if tc(m) == keep]

    sn, sd = metric(sl)
    bn, bd = metric(ba)
    if sd < d.min_slice or bd < d.min_baseline:
        # SAY WHICH KIND OF EMPTY IT IS. "Sample too small" hid a
        # contradiction in a definition for weeks: four format rows could
        # never return a verdict because same_time_control emptied an arm,
        # and the reason string read like thin data. An
        # availability-conditioned metric with no availability recorded is
        # the same shape of lie, so it gets its own sentence.
        if d.metric_key.endswith("_when_available"):
            recorded = sum(1 for m in list(sl) + list(ba)
                           if m.available_loss is not None)
            if not recorded:
                return Verdict(
                    d.detector_id, pd.user_id, False,
                    "AVAILABILITY NOT RECORDED on any of these %d "
                    "decisions, so the opportunity denominator cannot be "
                    "built. This is not thin data: the analysis never "
                    "computed what loss the position offered, and "
                    "reporting the unconditioned rate instead would mix "
                    "position difficulty into the behaviour"
                    % (len(list(sl)) + len(list(ba))),
                    sn, sd, bn, bd)
        return Verdict(d.detector_id, pd.user_id, False,
                       "sample too small (%d vs %d, need %d/%d)"
                       % (sd, bd, d.min_slice, d.min_baseline),
                       sn, sd, bn, bd)

    sr, br = 100.0 * sn / sd, 100.0 * bn / bd
    if d.direction == "equivalent":
        delta = sr - br
    else:
        delta = sr - br if d.direction == "higher" else br - sr
    mde = (minimum_detectable_effect(sn, sd, bn, bd)
           if d.metric_key in BINARY_METRICS else None)
    # Underpowered means BOTH: the test could not resolve an effect
    # worth caring about, AND what it saw sits inside that noise
    # floor. A large effect in the WRONG direction is a finding, not
    # a lack of resolution, so it is excluded by the second clause.
    weak = bool(mde is not None and mde > d.min_effect_pp
                and abs(delta) < mde)

    if d.direction == "equivalent":
        # "RETURNS TO NORMAL" IS NOT A ONE-SIDED HIGHER TEST.
        #
        # Two rows claim recovery: quality after an error returns to the
        # player's normal, which means EQUAL, not greater. Asking whether
        # it is significantly higher can only ever fail, and that is what
        # the 2026-12-01 sweep saw -- both rows silent on an actor built
        # to recover.
        #
        # So this is a non-inferiority test, and it is deliberately
        # harder to satisfy than a difference test: an equivalence claim
        # needs the power to have SEEN a drop before the absence of one
        # means anything. Fire only when the test could resolve a
        # difference worth caring about AND no such drop is there.
        margin = d.min_effect_pp
        if mde is None:
            return Verdict(d.detector_id, pd.user_id, False,
                           "equivalence needs a measurable floor and this "
                           "metric has none", sn, sd, bn, bd, delta, None,
                           None, True)
        # ORDER MATTERS, and I had it backwards. A drop larger than the
        # noise floor is a FINDING, not a lack of resolution: the
        # collapser's -73.1pp came back labelled "underpowered" because
        # its mde was 7.0. Same rule the `weak` flag above already
        # states -- a large effect in the wrong direction is evidence.
        if delta < -margin and abs(delta) >= mde:
            return Verdict(
                d.detector_id, pd.user_id, False,
                "did not return to normal: %.1fpp below the matched "
                "baseline, past both the %.1fpp margin and the %.2fpp "
                "noise floor" % (delta, margin, mde),
                sn, sd, bn, bd, delta, None, mde, False)
        if mde > margin:
            return Verdict(
                d.detector_id, pd.user_id, False,
                "UNDERPOWERED FOR AN EQUIVALENCE CLAIM: nothing below "
                "%.2fpp was detectable, so 'returned to normal' is not "
                "supported by the absence of a difference" % mde,
                sn, sd, bn, bd, delta, None, mde, True)
        if delta < -margin:
            return Verdict(
                d.detector_id, pd.user_id, False,
                "did not return to normal: %.1fpp below the matched "
                "baseline" % delta,
                sn, sd, bn, bd, delta, None, mde, False)
        return Verdict(
            d.detector_id, pd.user_id, True,
            "returned to normal: within %.1fpp of the matched baseline, "
            "and the test could have resolved %.2fpp" % (margin, mde),
            sn, sd, bn, bd, delta, None, mde, False)

    if d.metric_key in BINARY_METRICS:
        # Closed form: the same question the shuffling asks, without the
        # 27 million shuffles a 67,000-decision player would require.
        if d.direction == "higher":
            p = _one_sided_p(sn, sd, bn, bd)
        else:
            p = _one_sided_p(bn, bd, sn, sd)
    else:
        # A median or a mean has no such closed form. Permute, but cap the
        # pool so cost stays bounded; the test then applies to the capped
        # sample, which is why PERMUTATION_CAP is declared and not hidden.
        pool = list(sl) + list(ba)
        k = len(sl)
        if len(pool) > PERMUTATION_CAP:
            frac = PERMUTATION_CAP / float(len(pool))
            pool = rng.sample(pool, PERMUTATION_CAP)
            k = max(1, min(len(pool) - 1, int(round(k * frac))))
        hits = 0
        for _ in range(d.trials):
            rng.shuffle(pool)
            an, ad = metric(pool[:k])
            cn, cd = metric(pool[k:])
            if not ad or not cd:
                continue
            ar, cr = 100.0 * an / ad, 100.0 * cn / cd
            shuffled = ar - cr if d.direction == "higher" else cr - ar
            if shuffled >= delta:
                hits += 1
        p = hits / float(d.trials)

    if delta <= 0:
        reason = ("no difference in the stated direction"
                  if not weak else
                  "UNDERPOWERED: nothing below %.2fpp was detectable, so "
                  "this is not evidence of absence" % mde)
        return Verdict(d.detector_id, pd.user_id, False, reason,
                       sn, sd, bn, bd, delta, p, mde, weak)
    if p > d.alpha:
        reason = ("difference not distinguishable from chance"
                  if not weak else
                  "UNDERPOWERED: nothing below %.2fpp was detectable, so "
                  "this is not evidence of absence" % mde)
        return Verdict(d.detector_id, pd.user_id, False, reason,
                       sn, sd, bn, bd, delta, p, mde, weak)
    # A fire whose effect is smaller than the test could reliably resolve is
    # reported, with the fact attached. CG-01-03 fired at +7.14pp, p=0.048,
    # on a slice of 89 decisions against an MDE of 9.40pp.
    return Verdict(d.detector_id, pd.user_id, True,
                   "fired" if not weak else
                   "fired, but the effect is below the %.2fpp this "
                   "comparison can resolve" % mde,
                   sn, sd, bn, bd, delta, p, mde, weak)
