"""Actors, controls and comparable corpora, built from the position bank.

This is the machinery behind Mohit's ten conditions of 2026-12-01. What
it does, and which condition each part answers:

  Dials + Actor          the behaviour, declared as a policy
  ROLE_RECIPES           six roles per scene, not one actor and one
                         control                                    (1)
  synthesize()           every actor plays THE SAME trunks in the same
                         order against the same opponents, so
                         comparability is true by construction rather
                         than matched afterwards                    (2)
  comparability()        and then measured anyway, and asserted      (2)
  strength parameter     the caricature is one point on a sweep      (3)
  state_of()             seven states, and silence that is not an
                         answer never counts as a pass               (4)
  metamorphic()          one property changed, expected change
                         verified                                    (6)
  INJECTION              only L0 is written; every derived field is
                         computed by the real pipeline               (7)

WHY A DIAL AND NOT A PROFILE. The previous harness had five hand-made
profiles and, inside them, GameFacts was built with time_control="blitz",
user_color="white", result="draw", won=False and lost=False for every
single game, and index_in_session, wins_before, is_capture, is_check,
forcing and secs_ratio were never set at all. Every game-level slice was
a constant, so no detector reading colour, format, result, streak,
session or move-kind could fire whatever the player did. That is the real
reason 37 of 39 reported nothing on 2026-11-30, and it was not a power
problem.

ONE DELIBERATE DISAGREEMENT WITH PRODUCTION. `is_critical` here means the
ENGINE's branching -- best move at least 100cp better than the second
best -- computed before the player chooses. Production sets is_critical
from the player's own cp_loss, which makes it the error label itself and
is why it correlates perfectly with error. Using the stored definition
would build that circularity into every test, so the harness uses the
independent one and says so.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from typing import (Any, Dict, List, Mapping, Optional, Sequence, Set,
                    Tuple)

from services.detector_test_vocabulary import (
    ControlRole, EvalState, InjectionLayer, Shape)

__all__ = [
    "Dials", "Actor", "Corpus", "synthesize", "comparability",
    "state_of", "ROLE_RECIPES", "recipe_for", "FORMATS", "metamorphic",
]

#: THE RATE DIALS, LISTED. Not matched by prefix.
#:
#: _scaled rescaled any float field whose name began with "late_",
#: "in_", "after_" and so on. Adding `late_hour_share` -- a SHARE of
#: games, not an error rate -- therefore made every extreme actor play
#: 90% of its games at 23:00. The scheduler advances to the next
#: occurrence of that hour, which put up to a day between games, which
#: split every session into one game, which made `late_in_session`
#: impossible, which made the session-fatigue and warm-up rows abstain.
#: Two rows that passed yesterday broke on a field name.
#:
#: A prefix is a guess about meaning. This is the list.
RATE_DIALS = frozenset({
    "when_winning", "when_losing", "when_critical", "when_not_critical",
    "vs_stronger", "vs_weaker", "after_own_blunder", "after_a_loss",
    "during_loss_streak", "during_win_streak", "first_in_session",
    "late_in_session", "in_long_session", "after_break", "low_clock",
    "after_material_gain", "after_material_loss", "late_hour",
    "queens_off", "opposite_castling", "asymmetrical",
    "volatile_per_game",
})

#: The confounder control's uniform error rate. High enough to populate
#: both arms of a narrow slice; the point of the role is the SIZE of his
#: errors varying by context, not how often he errs.
CONFOUNDER_ERROR_RATE = 0.25

#: The epoch the synthetic schedule starts from. Fixed so a corpus is
#: reproducible: a harness whose timestamps move is not a measurement.
EPOCH = datetime(2026, 1, 5, 18, 0, tzinfo=timezone.utc)

FORMATS = ("bullet", "blitz", "rapid", "classical")
#: Seconds a format affords, used for the clock dial's budget.
FORMAT_BUDGET = {"bullet": 60.0, "blitz": 300.0, "rapid": 600.0,
                 "classical": 1800.0}


@dataclass(frozen=True)
class Dials:
    """One actor's policy. Every field is a dial from the approved spec.

    An error rate is the chance of choosing a WORSE ranked move at a
    decision where such a move exists at `severity_cp` or more. Where a
    context rate is None the base rate applies, so an actor pushes one
    dial and leaves the rest at the control's setting.
    """
    # --- the error dials ------------------------------------------------
    base_error: float = 0.02
    severity_cp: int = 100
    when_winning: Optional[float] = None
    when_losing: Optional[float] = None
    when_critical: Optional[float] = None
    when_not_critical: Optional[float] = None
    vs_stronger: Optional[float] = None
    vs_weaker: Optional[float] = None
    after_own_blunder: Optional[float] = None
    #: How many plies the post-blunder effect lasts. Matches the
    #: detector's window so actor and detector mean the same thing.
    after_blunder_plies: int = 10
    during_loss_streak: Optional[float] = None
    during_win_streak: Optional[float] = None
    first_in_session: Optional[float] = None
    late_in_session: Optional[float] = None
    in_long_session: Optional[float] = None
    after_break: Optional[float] = None
    low_clock: Optional[float] = None
    after_material_gain: Optional[float] = None
    after_material_loss: Optional[float] = None
    late_hour: Optional[float] = None
    by_phase: Mapping[str, float] = field(default_factory=dict)
    by_centre: Mapping[str, float] = field(default_factory=dict)
    by_colour: Mapping[str, float] = field(default_factory=dict)
    by_format: Mapping[str, float] = field(default_factory=dict)
    queens_off: Optional[float] = None
    opposite_castling: Optional[float] = None
    asymmetrical: Optional[float] = None
    volatile_per_game: Optional[float] = None

    # --- the clock dials ------------------------------------------------
    base_seconds: float = 15.0
    seconds_when_critical: Optional[float] = None
    seconds_when_winning: Optional[float] = None
    seconds_when_not_critical: Optional[float] = None
    seconds_in_opening: Optional[float] = None
    rush_when_error: bool = False
    ignore_clock: bool = False

    # --- the choice dial ------------------------------------------------
    #: capture | check | forcing | quiet | passive | active | sacrifice
    prefer: Optional[str] = None
    #: A style AXIS from services.style_choice, biased on instead of a
    #: move kind. The style rows read an axis (creates_threat,
    #: gives_material, is_forcing...), so an actor biasing on "capture"
    #: while the detector reads "creates_threat" shifts the rate barely
    #: at all -- measured on the probe bank, 0.252 against a 0.207
    #: baseline. The actor must reach for the same property the detector
    #: is watching.
    #:
    #: NOT CIRCULAR, but narrower than it looks: the axis is a BOARD
    #: description of a move, not the detector's verdict, so the detector
    #: still has to notice it among sound alternatives and turn it into a
    #: rate. What this tests is the choice-detection and rate path. It
    #: does NOT validate the axis definition itself, and no outside
    #: label set exists that could -- the Lichess themes are entirely
    #: tactical, with no positional or stylistic label in all 74.
    prefer_axis: Optional[str] = None
    #: True to bias TOWARD the axis, False to bias away from it.
    prefer_axis_value: bool = True
    prefer_rate: float = 0.0
    #: A preference actor never errs: the bias is among SOUND moves, so
    #: the move chosen is within `sound_margin_cp` of the best.
    sound_only: bool = False
    sound_margin_cp: int = 25

    # --- the evidence dial ----------------------------------------------
    #: Cap the corpus, for the insufficient-evidence role.
    max_games: Optional[int] = None
    #: Cap DECISIONS rather than games. A move-scope row's unit is a
    #: choice, so three games is ~100 choices and not thin at all -- the
    #: style rows fired on it at p=6.5e-13. A game-level row's unit is a
    #: game, so three games is three observations. The role has to be
    #: thin in the detector's OWN unit or it tests nothing.
    max_decisions: Optional[int] = None

    #: A context whose rate REPLACES the max instead of joining it.
    #: Needed because several rows are about being BETTER somewhere --
    #: defensive resilience, strong-opponent focus, break effectiveness --
    #: and a max over candidates can only ever push a rate up.
    rate_overrides: Mapping[str, float] = field(default_factory=dict)

    #: THE DIFFICULTY CONFOUND, built properly.
    #:
    #: The first confounder control filtered the corpus down to the one
    #: context the clause names. That removed the comparison the detector
    #: needs -- a conditioned rate is the context against the player's own
    #: baseline, and with only the context left there is no baseline, so
    #: the detector abstained and the role tested nothing.
    #:
    #: The honest construction keeps every context and changes the
    #: POSITIONS instead. The policy is identical everywhere -- a clean 2%
    #: player -- but inside the named context his occasional error is
    #: drawn from the worst move available, and outside it from the
    #: mildest. The measured error rate therefore rises in that context
    #: with no change in behaviour whatsoever, which is exactly what
    #: CG-01-09's own clause warns about: winning positions are harder to
    #: convert, so a higher error rate there may be difficulty.
    harsh_in_context: Optional[str] = None

    #: Requeue in a fraction of his normal gap after a loss. The
    #: revenge-queue and tilt rows read the gap BETWEEN games, so it has
    #: to depend on what just happened -- which means it cannot be fixed
    #: before the walk knows the results.
    requeue_fast_after_loss: Optional[float] = None
    #: Share of games played late at night. NOT "all of them": an actor
    #: who only ever plays late leaves the detector no daytime band to
    #: compare against, and it correctly skipped for want of one.
    late_hour_share: float = 0.0
    #: Error rate in the game FOLLOWING a loss. Distinct from
    #: after_own_blunder, which is within a single game: the tilt row is
    #: about the next game, and nothing expressed that.
    after_a_loss: Optional[float] = None

    #: How his LOST games end: "timeout" for a flagger, "abandonment"
    #: for someone who leaves. Only lost games, because resigning a won
    #: game is not a thing.
    terminate_as: Optional[str] = None

    #: Force every game's result. Win-streak deterioration says errors
    #: rise "despite continued favorable results", which the default
    #: errors-cause-losses rule makes impossible to stage.
    force_result: Optional[str] = None


@dataclass(frozen=True)
class Actor:
    key: str
    role: ControlRole
    dials: Dials
    note: str = ""


@dataclass
class Corpus:
    """One actor's synthesized evidence, plus what it is made of."""
    actor: Actor
    player_data: Any
    games: List[Dict[str, Any]]
    decisions: int
    injected_errors: int
    eligible: int
    layer: InjectionLayer = InjectionLayer.L0_MOVES
    diagnostics: Dict[str, Any] = field(default_factory=dict)
    #: (fen, chosen uci, the bank's ranked list) per decision, so a
    #: MOVE-scope detector can be replayed over the same choices without
    #: re-running an engine: the bank's ranked list IS multi-PV.
    chosen: List[Dict[str, Any]] = field(default_factory=list)


# --------------------------------------------------------------------------
# The six roles, built from one fault description.
# --------------------------------------------------------------------------
def _scaled(d: Dials, strength: float) -> Dials:
    """Rescale every pushed context rate to `strength`, leaving the base.

    This is what makes condition 3 cheap: a scene is defined once at
    caricature strength and re-run at any strength without re-authoring.
    """
    out: Dict[str, Any] = {}
    for name in d.__dataclass_fields__:
        v = getattr(d, name)
        if name in ("base_error", "severity_cp", "sound_margin_cp",
                    "max_games", "sound_only", "prefer", "rush_when_error",
                    "ignore_clock"):
            continue
        if name in RATE_DIALS and v is not None:
            out[name] = strength
        elif isinstance(v, dict) and v and name.startswith("by_"):
            # keep which keys are pushed; rescale the pushed ones
            hi = max(v.values())
            out[name] = {k: (strength if val >= hi else d.base_error)
                         for k, val in v.items()}
    if d.prefer or d.prefer_axis:
        out["prefer_rate"] = strength
    return replace(d, **out) if out else d


def _weaken_everywhere(d: Dials, rate: float) -> Dials:
    """The weak control: errs a lot, uniformly, with NO context pattern.

    This is the role the old harness had no answer for, and the one that
    separates a behaviour from plain mistake frequency.
    """
    flat: Dict[str, Any] = {"base_error": rate}
    for name in d.__dataclass_fields__:
        v = getattr(d, name)
        if name in RATE_DIALS and v is not None:
            flat[name] = None
        elif isinstance(v, dict) and name.startswith("by_"):
            flat[name] = {}
    flat["prefer"] = None
    flat["prefer_axis"] = None
    flat["prefer_rate"] = 0.0
    # AND the overrides, for the same reason the inverter needed them.
    # The weak control is defined by having NO context pattern at all,
    # and rate_overrides is a context pattern. Leaving it in place meant
    # the "weak control" for strong-opponent focus and defensive
    # resilience still carried the behaviour, fired exactly like the
    # actor, and the scene reported a detector that cannot tell a
    # behaviour from plain weakness. It was the control that was broken.
    flat["rate_overrides"] = {}
    flat["harsh_in_context"] = None
    flat["requeue_fast_after_loss"] = None
    flat["terminate_as"] = None
    flat["late_hour_share"] = 0.0
    return replace(d, **{k: v for k, v in flat.items()
                         if k in d.__dataclass_fields__})


def _invert(d: Dials) -> Dials:
    """The inverted actor: the same dial pushed the other way.

    Implemented by swapping the pushed context for its opposite where one
    exists, so "errs when winning" becomes "errs when losing".
    """
    OPPOSITE = {
        "when_winning": "when_losing", "when_losing": "when_winning",
        "when_critical": "when_not_critical",
        "when_not_critical": "when_critical",
        "vs_stronger": "vs_weaker", "vs_weaker": "vs_stronger",
        "during_loss_streak": "during_win_streak",
        "during_win_streak": "during_loss_streak",
        "first_in_session": "late_in_session",
        "late_in_session": "first_in_session",
        "after_material_gain": "after_material_loss",
        "after_material_loss": "after_material_gain",
    }
    out: Dict[str, Any] = {}
    for a, b in OPPOSITE.items():
        va = getattr(d, a)
        if va is not None:
            out[a] = None
            out[b] = va
    # RATE OVERRIDES MUST BE MIRRORED TOO.
    #
    # The three better-somewhere rows carry their behaviour in
    # rate_overrides, not in a pushed context rate, and the inverter
    # ignored it -- so the "inverted actor" for strong-opponent focus and
    # defensive resilience was IDENTICAL to the actor, fired exactly like
    # it, and the scene reported a detector that cannot tell a behaviour
    # from its opposite. Measured on a uniform player, the opponent-band
    # metrics differ by only ~1.3pp, so no structural artifact explained
    # it. The harness did.
    if d.rate_overrides:
        mirrored = {}
        for name, rate in d.rate_overrides.items():
            mirrored[OPPOSITE.get(
                "when_" + name,
                {"losing": "winning", "winning": "losing",
                 "vs_stronger": "vs_weaker", "vs_weaker": "vs_stronger",
                 "after_break": "late_in_session",
                 "late_in_session": "after_break",
                 "critical": "not_critical",
                 "not_critical": "critical"}.get(name, name)
            ).replace("when_", "")] = rate
        out["rate_overrides"] = mirrored
    if d.prefer:
        MIRROR = {"capture": "quiet", "quiet": "capture",
                  "check": "quiet", "forcing": "quiet",
                  "active": "passive", "passive": "active",
                  "sacrifice": "quiet"}
        out["prefer"] = MIRROR.get(d.prefer, "quiet")
    return replace(d, **out) if out else d


#: How each role is derived from the fault's own dials. Condition 1.
ROLE_RECIPES: Dict[ControlRole, str] = {
    ControlRole.EXTREME_ACTOR: "the fault's dials at the test strength",
    ControlRole.HEALTHY_CONTROL: "base error 2%, no dial pushed",
    ControlRole.WEAK_CONTROL: "base error 25% everywhere, no dial pushed",
    ControlRole.CONFOUNDER_CONTROL:
        "a uniform 25% error policy everywhere, with the CONSEQUENCES of "
        "an error harsher inside the context the clause names -- so "
        "difficulty, not behaviour, explains any rate difference",
    ControlRole.INVERTED_ACTOR: "the same dial pushed the opposite way",
    ControlRole.INSUFFICIENT_EVIDENCE_ACTOR:
        "the fault's dials at the test strength, on 3 games only",
}


def recipe_for(role: ControlRole, fault: Dials, strength: float,
               weak_rate: float = 0.25) -> Dials:
    """Derive one role's dials from the fault description."""
    if role is ControlRole.EXTREME_ACTOR:
        return _scaled(fault, strength)
    if role is ControlRole.HEALTHY_CONTROL:
        return Dials(base_error=0.02, base_seconds=fault.base_seconds,
                     severity_cp=fault.severity_cp)
    if role is ControlRole.WEAK_CONTROL:
        return _weaken_everywhere(fault, weak_rate)
    if role is ControlRole.CONFOUNDER_CONTROL:
        # A MODERATE rate, not 2%. The confounder's defining property is
        # that his POLICY is uniform while the consequences differ by
        # context -- not that he plays well. At 2% he produced too few
        # errors inside a ten-ply window to power anything, so the role
        # abstained on three post-blunder rows and the judge correctly
        # called that a test that did not run. 25% errors, uniform
        # everywhere, harsher only where the clause says difficulty
        # explains it.
        return Dials(base_error=CONFOUNDER_ERROR_RATE,
                     base_seconds=fault.base_seconds,
                     severity_cp=fault.severity_cp)
    if role is ControlRole.INVERTED_ACTOR:
        return _scaled(_invert(fault), strength)
    if role is ControlRole.INSUFFICIENT_EVIDENCE_ACTOR:
        return replace(_scaled(fault, strength), max_games=3)
    raise ValueError("unknown role %r" % role)


# --------------------------------------------------------------------------
# Synthesis: L0 only.
# --------------------------------------------------------------------------
def _ctx_rate(d: Dials, ctx: Mapping[str, Any]) -> float:
    """The error probability at this decision, from the pushed dials.

    The MAXIMUM of the applicable dials, not a sum: two pushed contexts
    coinciding must not produce a rate above 1.
    """
    cands = [d.base_error]

    def add(v):
        if v is not None:
            cands.append(v)

    if ctx["winning"]:
        add(d.when_winning)
    if ctx["losing"]:
        add(d.when_losing)
    if ctx["critical"]:
        add(d.when_critical)
    else:
        add(d.when_not_critical)
    if ctx["vs_stronger"]:
        add(d.vs_stronger)
    if ctx["vs_weaker"]:
        add(d.vs_weaker)
    if ctx["after_own_blunder"]:
        add(d.after_own_blunder)
    if ctx.get("after_a_loss"):
        add(d.after_a_loss)
    if ctx["loss_streak"]:
        add(d.during_loss_streak)
    if ctx["win_streak"]:
        add(d.during_win_streak)
    if ctx["first_in_session"]:
        add(d.first_in_session)
    if ctx["late_in_session"]:
        add(d.late_in_session)
    if ctx["in_long_session"]:
        add(d.in_long_session)
    if ctx["after_break"]:
        add(d.after_break)
    if ctx["low_clock"]:
        add(d.low_clock)
    if ctx["after_material_gain"]:
        add(d.after_material_gain)
    if ctx["after_material_loss"]:
        add(d.after_material_loss)
    if ctx["late_hour"]:
        add(d.late_hour)
    if not ctx["queens_on"]:
        add(d.queens_off)
    if ctx["castle_side"] == "opposite":
        add(d.opposite_castling)
    if not ctx["symmetrical"]:
        add(d.asymmetrical)
    if d.by_phase:
        add(d.by_phase.get(ctx["phase"]))
    if d.by_centre:
        add(d.by_centre.get(ctx["centre"]))
    if d.by_colour:
        add(d.by_colour.get(ctx["colour"]))
    if d.by_format:
        add(d.by_format.get(ctx["format"]))
    if d.volatile_per_game is not None and ctx["hot_game"]:
        add(d.volatile_per_game)

    # An override wins outright. It is the only way to say "and he is
    # BETTER here", which three registered rows are entirely about.
    for name, rate in (d.rate_overrides or {}).items():
        hit = ctx.get(name)
        if name == "queens_off":
            hit = not ctx["queens_on"]
        elif name == "asymmetrical":
            hit = not ctx["symmetrical"]
        if hit:
            return min(1.0, float(rate))
    return min(1.0, max(cands))


def _seconds(d: Dials, ctx: Mapping[str, Any], erred: bool) -> float:
    if d.ignore_clock:
        return d.base_seconds
    s = d.base_seconds
    if ctx["critical"] and d.seconds_when_critical is not None:
        s = d.seconds_when_critical
    elif not ctx["critical"] and d.seconds_when_not_critical is not None:
        s = d.seconds_when_not_critical
    if ctx["winning"] and d.seconds_when_winning is not None:
        s = d.seconds_when_winning
    if ctx["phase"] == "opening" and d.seconds_in_opening is not None:
        s = d.seconds_in_opening
    if erred and d.rush_when_error:
        s = min(s, 2.0)
    return max(0.1, s)


def _choose(node: Mapping[str, Any], d: Dials, erred: bool,
            board_kind: Mapping[str, bool],
            rng: random.Random, ctx_hit: bool = False) -> Tuple[str, float]:
    """Choose a move from the bank's ranked list: (uci, cp_loss).

    The cp_loss is real Stockfish arithmetic over real ranked
    evaluations, never a number this module invents.
    """
    ranked = [r for r in node["ranked"] if r.get("cp") is not None]
    if not ranked:
        return node["played_uci"], 0.0
    best = ranked[0]["cp"]

    if erred:
        bad = [r for r in ranked if (best - r["cp"]) >= d.severity_cp]
        if d.harsh_in_context and bad:
            # The difficulty confound: same 2% policy, worse consequences
            # inside the named context and milder ones outside it.
            if ctx_hit:
                worst = min(bad, key=lambda r: r["cp"])
                return worst["uci"], float(best - worst["cp"])
            mild = [r for r in ranked if 0 < (best - r["cp"])
                    < d.severity_cp]
            if mild:
                least = max(mild, key=lambda r: r["cp"])
                return least["uci"], float(best - least["cp"])
            return ranked[0]["uci"], 0.0
        if bad:
            # Capture temptation, check temptation and premature sacrifice
            # are all "chose a BAD move OF THIS KIND". Without this the
            # kind would only ever be expressed among sound moves and
            # those three rows could not be staged at all.
            if d.prefer and not d.sound_only:
                of_kind = [r for r in bad
                           if board_kind.get(r["uci"] + ":" + d.prefer)]
                if of_kind:
                    chosen = rng.choice(of_kind)
                    return chosen["uci"], float(best - chosen["cp"])
            chosen = rng.choice(bad)
            return chosen["uci"], float(best - chosen["cp"])
        # No error of the required size exists here. Play the best move:
        # pretending otherwise would put an error in the numerator that
        # the position never offered.
        return ranked[0]["uci"], 0.0

    if d.prefer_axis and d.prefer_rate and rng.random() < d.prefer_rate:
        import chess
        from services.style_choice import characterise
        try:
            board = chess.Board(node["fen"])
        except Exception:
            board = None
        if board is not None:
            pool = [r for r in ranked
                    if (best - r["cp"]) <= d.sound_margin_cp]
            wanted = []
            for r in pool:
                try:
                    mv = chess.Move.from_uci(r["uci"])
                except Exception:
                    continue
                if mv not in board.legal_moves:
                    continue
                ch = characterise(board, mv)
                if bool(getattr(ch, d.prefer_axis, None)) is                         d.prefer_axis_value:
                    wanted.append(r)
            if wanted:
                chosen = rng.choice(wanted)
                return chosen["uci"], float(best - chosen["cp"])

    if d.prefer and d.prefer_rate and rng.random() < d.prefer_rate:
        # Among SOUND moves only, when sound_only -- a preference is not
        # an error and must never be scored as one.
        pool = [r for r in ranked
                if (best - r["cp"]) <= d.sound_margin_cp] if d.sound_only \
            else ranked
        wanted = [r for r in pool if board_kind.get(r["uci"] + ":"
                                                    + d.prefer)]
        if wanted:
            chosen = rng.choice(wanted)
            return chosen["uci"], float(best - chosen["cp"])
    return ranked[0]["uci"], 0.0


#: Memoized per (fen, moves). The same positions are replayed by every
#: role, every strength and every detector, so without this the sweep
#: spends its whole life re-parsing the same boards.
_KINDS_CACHE: Dict[Tuple[str, Tuple[str, ...]], Dict[str, bool]] = {}


def _move_kinds(fen: str, ucis: Sequence[str]) -> Dict[str, bool]:
    key = (fen, tuple(ucis))
    hit = _KINDS_CACHE.get(key)
    if hit is not None:
        return hit
    out = _move_kinds_uncached(fen, ucis)
    if len(_KINDS_CACHE) < 400000:
        _KINDS_CACHE[key] = out
    return out


def _move_kinds_uncached(fen: str, ucis: Sequence[str]) -> Dict[str, bool]:
    """Which of capture / check / forcing / quiet each move is.

    L0: read off the board, no engine and no detector.
    """
    import chess
    out: Dict[str, bool] = {}
    try:
        board = chess.Board(fen)
    except Exception:
        return out
    for u in ucis:
        try:
            mv = chess.Move.from_uci(u)
        except Exception:
            continue
        if mv not in board.legal_moves:
            continue
        cap = board.is_capture(mv)
        board.push(mv)
        chk = board.is_check()
        board.pop()
        # A sacrifice: the move puts a man where it can be taken for less
        # than it is worth. Read off the board by the same plain
        # attacker/defender count a beginner is taught.
        try:
            from services.board_facts import square_is_losing
            sac = bool(square_is_losing(board, mv))
        except Exception:
            sac = False
        out[u + ":capture"] = cap
        out[u + ":check"] = chk
        out[u + ":forcing"] = cap or chk
        out[u + ":quiet"] = not (cap or chk)
        out[u + ":active"] = chk or cap
        out[u + ":passive"] = not (cap or chk)
        out[u + ":sacrifice"] = sac
        out[u + ":_is_capture"] = cap
        out[u + ":_is_check"] = chk
    return out


def synthesize(bank: Mapping[str, Any], actor: Actor, strength: float,
               n_games: int, seed: int = 7,
               context_filter: Optional[str] = None) -> Corpus:
    """Build one actor's corpus from the shared bank. Writes L0 only.

    `context_filter` restricts the corpus to one context, which is how the
    confounder control is built: same clean 2% player, but seen only in
    the context the clause names as its confound.
    """
    from services.behaviour_conditioned_rate import (
        GameFacts, MoveFacts, PlayerData)
    from services import player_game_sequence as pgs

    rng = random.Random(seed)
    # A SEPARATE stream for the schedule, so adding or removing a
    # per-decision draw cannot shift which formats the games get.
    fmt_rng = random.Random(seed * 7919 + 13)
    d = actor.dials
    trunks = list(bank["trunks"])[:n_games if not d.max_games
                                 else min(n_games, d.max_games)]

    # --- the synthetic schedule (L0): sessions, breaks, hours ----------
    # Eight games a sitting, a long sitting every fifth, a real break
    # between sittings. Fixed, so every actor meets the same structure.
    games_l0: List[Dict[str, Any]] = []
    when = EPOCH
    session_i, session_n = 0, 0
    for gi, tr in enumerate(trunks):
        size = 20 if (gi // 8) % 5 == 4 else 8
        if session_n >= size:
            when = when + timedelta(minutes=600)      # a real break
            session_i += 1
            session_n = 0
        else:
            when = when + timedelta(minutes=12)
        session_n += 1
        # NOT gi % 4. Session sizes are 8 and 16, both multiples of 4,
        # so a positional format made the first game of EVERY session
        # bullet -- "first_in_session" and "bullet" became the same
        # slice, and same_time_control then emptied one arm of the
        # warm-up row. Two contextual factors must never be functions of
        # each other. A seeded draw keeps it reproducible.
        fmt = FORMATS[fmt_rng.randrange(len(FORMATS))]
        colour = "white" if tr.get("user_white") else "black"
        gap = tr.get("rating_gap")
        try:
            gap = int(gap) if gap is not None else 0
        except Exception:
            gap = 0
        # Spread the opponent bands evenly so no actor sees more strong
        # opponents than another.
        band = (gi % 3)
        gap = (220 if band == 0 else (-220 if band == 1 else 10))
        games_l0.append({
            "game_id": "%s_g%03d" % (actor.key, gi),
            "trunk": tr,
            "played_at": when,
            "user_color": colour,
            "time_control": fmt,
            "rating_gap": gap,
            "user_rating": 1400,
            "session_hint": session_i,
            "index_in_session": session_n - 1,
            "planned_session_size": size,
            "after_break": (session_n == 1 and gi > 0),
        })

    # --- walk the games, choose moves, carry state ---------------------
    decisions = injected = eligible = 0
    chosen_log: List[Dict[str, Any]] = []
    rows: List[Tuple[str, Dict[str, Any]]] = []
    results: Dict[str, str] = {}
    terminations: Dict[str, str] = {}
    win_streak = loss_streak = 0
    diag_ctx: Dict[str, int] = {}

    # The schedule's session structure is fixed above because it does not
    # depend on results. The TIMESTAMPS do: a player who requeues fast
    # after a loss cannot be scheduled before the losses are known. So
    # they are recomputed here, in order, as each result lands.
    when = EPOCH
    prev_lost = False
    for g in games_l0:
        if g["index_in_session"] == 0 and g is not games_l0[0]:
            when = when + timedelta(minutes=600)
        else:
            gap = 12.0
            if d.requeue_fast_after_loss is not None and prev_lost:
                gap = max(0.2, 12.0 * d.requeue_fast_after_loss)
            when = when + timedelta(minutes=gap)
        if d.late_hour_share:
            # Move to the NEXT occurrence of the wanted hour, never
            # backwards. Rewriting the hour in place broke the ordering:
            # consecutive games came out with a 0.0-minute gap, which the
            # revenge-queue threshold read as an unusually fast requeue
            # and fired the tilt row on a player who never requeued at
            # all. A schedule that is not monotonic is not a schedule.
            want = 23 if rng.random() < d.late_hour_share else 14
            bumped = when.replace(hour=want, minute=when.minute)
            if bumped <= when:
                bumped = bumped + timedelta(days=1)
            when = bumped
        g["played_at"] = when

        hot = (d.volatile_per_game is not None and rng.random() < 0.5)
        # A real clock that drains, so "low clock" is a state he reaches
        # rather than a flag somebody sets.
        clock_left = FORMAT_BUDGET[g["time_control"]]
        seen_blunder_ply = None
        material = 0
        gerrs = 0
        for node in g["trunk"]["nodes"]:
            ranked = [r for r in node["ranked"] if r.get("cp") is not None]
            if not ranked:
                continue
            ev = ranked[0]["cp"]
            facts = node.get("facts") or {}
            ctx = {
                "winning": ev >= 200, "losing": ev <= -200,
                "critical": bool(node.get("is_critical")),
                "vs_stronger": g["rating_gap"] >= 150,
                "vs_weaker": g["rating_gap"] <= -150,
                # WINDOWED to match the detector's own definition
                # (plies_since_blunder 1..10). An unwindowed dial put the
                # behaviour in BOTH arms of the matched comparison, so
                # nothing could be measured and the detector looked blind.
                "after_own_blunder": (
                    seen_blunder_ply is not None
                    and 1 <= (node["ply"] - seen_blunder_ply)
                    <= d.after_blunder_plies),
                "after_a_loss": prev_lost,
                "loss_streak": loss_streak >= 3,
                "win_streak": win_streak >= 3,
                # FIXED 2026-12-01. These five were hardcoded False, so
                # every session, break and clock dial was dead and the
                # four session rows failed looking like detector bugs. The
                # session fields come from the schedule, which does not
                # depend on results, so they can be known before the walk.
                "first_in_session": g["index_in_session"] == 0,
                "late_in_session": (
                    g["planned_session_size"] >= 4
                    and g["index_in_session"]
                    >= (2 * g["planned_session_size"]) // 3),
                "in_long_session": g["planned_session_size"] >= 12,
                "after_break": bool(g["after_break"]),
                "low_clock": clock_left <= 0.15 * FORMAT_BUDGET[
                    g["time_control"]],
                "after_material_gain": material > 0,
                "after_material_loss": material < 0,
                "late_hour": g["played_at"].hour >= 22,
                "phase": node.get("phase", "middlegame"),
                "centre": facts.get("centre", "semi_open"),
                "colour": g["user_color"], "format": g["time_control"],
                "queens_on": bool(facts.get("queens_on", True)),
                "castle_side": facts.get("castle_side", ""),
                "symmetrical": bool(facts.get("symmetrical", True)),
                "hot_game": hot,
            }
            if context_filter and not ctx.get(context_filter):
                continue
            if d.max_decisions is not None and decisions >= d.max_decisions:
                break

            is_elig = bool((node.get("eligible") or {}).get(
                str(d.severity_cp), node.get("available_loss", 0)
                >= d.severity_cp))
            if is_elig:
                eligible += 1
            p = _ctx_rate(d, ctx)
            erred = is_elig and (rng.random() < p)

            kinds = _move_kinds(node["fen"],
                                [r["uci"] for r in ranked]) \
                if (d.prefer and d.prefer_rate) else {}
            uci, cp_loss = _choose(
                node, d, erred, kinds, rng,
                ctx_hit=bool(d.harsh_in_context
                             and ctx.get(d.harsh_in_context)))
            if cp_loss >= d.severity_cp:
                injected += 1
                gerrs += 1
                if seen_blunder_ply is None:
                    seen_blunder_ply = node["ply"]
            decisions += 1
            for k, v in ctx.items():
                if v is True:
                    diag_ctx[k] = diag_ctx.get(k, 0) + 1

            chosen_log.append({"fen": node["fen"], "uci": uci,
                               "ranked": ranked, "phase": node.get(
                                   "phase", "middlegame"),
                               "cp_loss": cp_loss})
            k2 = _move_kinds(node["fen"], [uci])
            secs = _seconds(d, ctx, cp_loss >= d.severity_cp)
            budget = FORMAT_BUDGET[g["time_control"]]
            clock_left = max(0.0, clock_left - secs)
            rows.append((g["game_id"], {
                "move_number": 1 + node["ply"] // 2,
                "cp_loss": float(cp_loss),
                "eval_before": float(ev),
                "eval_after": float(ev - cp_loss),
                "is_best": cp_loss < 20.0,
                # ENGINE branching, not our cp_loss label. See the module
                # docstring: production's definition is the error label.
                "is_critical": bool(node.get("is_critical")),
                "is_sacrifice": False,
                "secs": float(secs),
                "is_capture": bool(k2.get(uci + ":_is_capture")),
                "is_check": bool(k2.get(uci + ":_is_check")),
                "forcing": bool(k2.get(uci + ":forcing")),
                "best_was_forcing": bool(
                    _move_kinds(node["fen"], [ranked[0]["uci"]])
                    .get(ranked[0]["uci"] + ":forcing")),
                "had_forcing_options": any(
                    _move_kinds(node["fen"], [r["uci"]])
                    .get(r["uci"] + ":forcing") for r in ranked[:3]),
                "phase": node.get("phase", "middlegame"),
                "secs_ratio": float(secs / (budget / 40.0)),
                "plies_since_blunder": (None if seen_blunder_ply is None
                                        else node["ply"] - seen_blunder_ply),
                # L1: what the position actually offered, from the bank's
                # ranked evaluations. The denominator the error rate needs.
                "available_loss": float(node.get("available_loss") or 0.0),
            }))
            material += 0

        # the result follows from how badly he played this game: L0.
        if d.force_result:
            lost = (d.force_result == "loss")
        else:
            lost = gerrs >= max(
                2, int(0.08 * max(1, len(g["trunk"]["nodes"]))))
        results[g["game_id"]] = "loss" if lost else "win"
        # L0: how the game ended. Without it CG-04-15 and CG-18-11 have
        # nothing to read, which is the same shape of gap as GameFacts'
        # result being a constant for every game.
        if d.terminate_as and lost:
            terminations[g["game_id"]] = d.terminate_as
        else:
            terminations[g["game_id"]] = ("resignation" if lost
                                          else "checkmate")
        prev_lost = lost
        if lost:
            loss_streak += 1
            win_streak = 0
        else:
            win_streak += 1
            loss_streak = 0

    # --- let the REAL sequence module compute sessions and streaks -----
    seq_input = [{"game_id": g["game_id"],
                  "played_at_utc": g["played_at"].isoformat(),
                  "result": results[g["game_id"]],
                  "user_color": g["user_color"],
                  "user_rating": g["user_rating"]} for g in games_l0]
    pos = pgs.positions(seq_input)

    pd = PlayerData(user_id=actor.key)
    for g in games_l0:
        gid = g["game_id"]
        p = pos.get(gid)
        res = results[gid]
        pd.games[gid] = GameFacts(
            game_id=gid, rating_gap=g["rating_gap"],
            time_control=g["time_control"], result=res,
            user_color=g["user_color"],
            played_at=g["played_at"].isoformat(),
            user_rating=g["user_rating"],
            won=(res == "win"), lost=(res == "loss"),
            termination=terminations.get(gid),
            index_in_session=(p.index_in_session if p
                              else g["index_in_session"]),
            session_size=(p.session_size if p
                          else g["planned_session_size"]),
            gap_before_minutes=(p.gap_before_minutes if p else None),
            wins_before=(p.wins_before if p else None),
            losses_before=(p.losses_before if p else None))
    for gid, r in rows:
        pd.moves.append(MoveFacts(game_id=gid, **r))

    return Corpus(actor=actor, player_data=pd, games=games_l0,
                  decisions=decisions, injected_errors=injected,
                  eligible=eligible, chosen=chosen_log,
                  diagnostics={"contexts": diag_ctx,
                               "results": {"win": sum(
                                   1 for v in results.values() if v == "win"),
                                   "loss": sum(1 for v in results.values()
                                               if v == "loss")}})


# --------------------------------------------------------------------------
# Condition 2, measured rather than assumed.
# --------------------------------------------------------------------------
def comparability(corpora: Sequence[Corpus]) -> Dict[str, Any]:
    """Are these corpora actually comparable on everything but behaviour?

    Shared trunks make this true by construction, so this function exists
    to catch the day that stops being true. It reports the spread of each
    contextual factor across corpora; anything but a near-zero spread on
    a factor that is not the behaviour under test is a confound.
    """
    out: Dict[str, Any] = {"n": len(corpora), "factors": {}}
    if not corpora:
        return out

    def dist(c: Corpus, key):
        vals: Dict[Any, int] = {}
        for m in c.player_data.moves:
            g = c.player_data.game_of(m)
            v = key(m, g)
            vals[v] = vals.get(v, 0) + 1
        tot = sum(vals.values()) or 1
        return {k: v / tot for k, v in vals.items()}

    FACTORS = {
        "time_control": lambda m, g: g.time_control if g else None,
        "user_color": lambda m, g: g.user_color if g else None,
        "rating_gap_band": lambda m, g: (
            "stronger" if (g and (g.rating_gap or 0) >= 150) else
            "weaker" if (g and (g.rating_gap or 0) <= -150) else "even"),
        "phase": lambda m, g: m.phase,
        "is_critical": lambda m, g: bool(m.is_critical),
    }
    for name, key in FACTORS.items():
        dists = [dist(c, key) for c in corpora]
        keys = set()
        for dd in dists:
            keys |= set(dd)
        spread = {}
        for k in keys:
            vs = [dd.get(k, 0.0) for dd in dists]
            spread[str(k)] = round(max(vs) - min(vs), 4)
        worst = max(spread.values()) if spread else 0.0
        out["factors"][name] = {"max_spread": worst, "by_value": spread,
                                "comparable": worst <= 0.02}
    out["eligible_spread"] = (max(c.eligible for c in corpora)
                              - min(c.eligible for c in corpora))
    out["decision_spread"] = (max(c.decisions for c in corpora)
                              - min(c.decisions for c in corpora))
    out["all_comparable"] = all(f["comparable"]
                                for f in out["factors"].values())
    return out


# --------------------------------------------------------------------------
# Condition 4: turn a bus result into exactly one state.
# --------------------------------------------------------------------------
#: The one reason `state_of` writes when a null could not see the effect
#: the row claims to care about. Written here and read by
#: `null_without_power` below, so no caller ever parses the sentence.
NULL_WITHOUT_POWER = "measured null with no power"


def null_without_power(reason: str) -> bool:
    """True when this reason says the null had no resolution behind it.

    A caller needs to tell the two silences apart: one where the sample
    resolved the question and the answer was no, and one where the
    sample could say nothing. Only the second may be rescued by a
    positive control elsewhere in the same scene.
    """
    return bool(reason) and reason.startswith(NULL_WITHOUT_POWER)


def _margin_for(detector_id: str) -> Optional[float]:
    """The smallest effect this row claims to care about, from the one
    file that defines it. Nothing here invents a number."""
    try:
        from data.conditioned_rate_definitions import ROWS
        from services.behaviour_conditioned_rate import Definition
    except ImportError:                                        # noqa: BLE001
        return None
    for row in ROWS:
        if row.detector_id != detector_id:
            continue
        if row.min_effect_pp is not None:
            return row.min_effect_pp
        # 121 of the 125 rows leave it unset and inherit the engine's
        # default, so the default is resolved HERE rather than treated as
        # "no margin" -- otherwise the check would be skipped for almost
        # every row, which is the bug with extra steps. Read off the
        # dataclass so there is one definition of it.
        import dataclasses
        for f in dataclasses.fields(Definition):
            if f.name == "min_effect_pp":
                return f.default if f.default is not dataclasses.MISSING \
                    else None
        return None
    return None


def state_of(detector_id: str, bus_out: Mapping[str, Any]) -> Tuple[
        EvalState, Optional[float], str]:
    """Read one detector's outcome out of a bus run, as ONE of the seven.

    The distinction the old harness lost: a row in `errors` is ERROR, a
    row in `skipped` is NOT_APPLICABLE or MISSING_DATA depending on its
    reason, a fired row carrying `_null` is a measured null and therefore
    NO_FIRE or ABSTAIN depending on whether it had the power to see
    anything, and a row in none of them was NOT_EXECUTED.
    """
    errs = bus_out.get("errors") or {}
    if detector_id in errs:
        return EvalState.ERROR, None, str(errs[detector_id])[:160]

    fired = bus_out.get("fired") or {}
    if detector_id in fired:
        v = fired[detector_id] or {}
        delta = v.get("delta")
        mde = v.get("mde_pp")
        if v.get("_null"):
            # THE BAR IS THE ROW'S OWN MARGIN, NOT A NUMBER I PICKED.
            #
            # This read `mde > 15.0`, an invented threshold, and it cost
            # three rows a sweep. CG-01-11 measured a null at mde 6.49pp
            # against a margin of 5.0pp: genuinely unable to see what the
            # row claims, and 6.49 < 15.0 called it "powered" and graded
            # it NO_FIRE. A detector that cannot see its own margin has
            # not said no, it has said nothing.
            margin = _margin_for(detector_id)
            if mde is None:
                return (EvalState.ABSTAIN, delta,
                        "%s: the comparison reported no resolution at all"
                        % NULL_WITHOUT_POWER)
            # AND A NULL ON AN EFFECT THE SAMPLE ALREADY RESOLVED IS A NO.
            #
            # The margin asks "could it have seen 2pp". That is the wrong
            # question when the observed effect is nowhere near 2pp.
            # CG-04-06's inverted actor measured -45.86pp with an mde of
            # 7.28pp: the sample resolves the effect six times over, and
            # the detector declined to fire on the wrong sign, which is
            # exactly right. Calling that "a null with no power" graded a
            # correct answer as no answer.
            if delta is not None and abs(delta) >= mde:
                return (EvalState.NO_FIRE, delta,
                        "measured null on a %+.1fpp effect this sample "
                        "resolves at %.1fpp" % (delta, mde))
            if margin is not None and mde > margin:
                return (EvalState.ABSTAIN, delta,
                        "%s: mde=%s against a %s margin"
                        % (NULL_WITHOUT_POWER, mde, margin))
            return (EvalState.NO_FIRE, delta,
                    "measured null, powered to %.1fpp" % mde)
        if v.get("underpowered"):
            # And a FIRE below the floor is not a clean yes either. The
            # engine says so in its own reason -- "fired, but the effect
            # is below the 2.68pp this comparison can resolve" -- and
            # grading that as FIRE made a clean player with no warm-up
            # effect look like a false positive in CG-04-06. A positive
            # needs its power the same way a null does.
            return (EvalState.ABSTAIN, delta,
                    "fired at %s but below the %spp this sample can "
                    "resolve" % (delta, mde))
        return EvalState.FIRE, delta, ""

    skipped = bus_out.get("skipped") or {}
    if detector_id in skipped:
        why = str(skipped[detector_id])
        low = why.lower()
        if any(w in low for w in ("missing", "no data", "absent",
                                 "unavailable", "not enough", "too few")):
            return EvalState.MISSING_DATA, None, why[:160]
        return EvalState.NOT_APPLICABLE, None, why[:160]

    return EvalState.NOT_EXECUTED, None, "not present in the bus result"


# --------------------------------------------------------------------------
# Condition 6: metamorphic relations.
# --------------------------------------------------------------------------
#: Each entry: change one property of the actor, and say what must happen
#: to the detector's answer. These are relations, not thresholds, so they
#: hold at every strength.
METAMORPHIC = {
    "reverse_opponent_bands": (
        "swap vs_stronger and vs_weaker",
        "a detector keyed on opponent strength must stop firing, and its "
        "mirror row must start"),
    "remove_the_context": (
        "move the pushed rate onto the base rate, same total errors",
        "a detector keyed on the CONTEXT must stop firing even though the "
        "error count is unchanged -- this is the test that separates a "
        "conditioned rate from a mistake count"),
    "rushed_but_correct": (
        "keep the short move times, remove the errors",
        "a detector reading speed as a fault must stop firing"),
    "errors_but_unhurried": (
        "keep the errors, restore normal move times",
        "a detector that claims rushing must stop firing"),
    "necessary_not_passive": (
        "make the passive move the objectively best one",
        "a detector calling it passivity must stop firing"),
}


def metamorphic(fault: Dials, relation: str, strength: float) -> Dials:
    """Apply one metamorphic change to a fault's dials."""
    d = _scaled(fault, strength)
    if relation == "reverse_opponent_bands":
        return replace(d, vs_stronger=d.vs_weaker, vs_weaker=d.vs_stronger)
    if relation == "remove_the_context":
        # Same expected number of errors, spread evenly instead of
        # concentrated in the context. The numerator stays, the pattern
        # goes.
        pushed = [getattr(d, n) for n in d.__dataclass_fields__
                  if isinstance(getattr(d, n), float)
                  and n.startswith(("when_", "vs_", "after_", "during_",
                                    "first_", "late_", "in_", "low_"))]
        flat = _weaken_everywhere(d, max(pushed) / 3.0 if pushed
                                  else d.base_error)
        return flat
    if relation == "rushed_but_correct":
        return replace(_weaken_everywhere(d, 0.02),
                       base_seconds=1.5, seconds_when_critical=1.5)
    if relation == "errors_but_unhurried":
        return replace(d, base_seconds=30.0, seconds_when_critical=30.0,
                       seconds_when_winning=30.0, rush_when_error=False)
    if relation == "necessary_not_passive":
        return replace(d, prefer=None, prefer_rate=0.0)
    raise ValueError("unknown metamorphic relation %r" % relation)


# --------------------------------------------------------------------------
# Move-scope detectors over the same corpus.
#
# Eleven of the authored scenes are on MOVE-scope rows -- the whole
# CG-06 style family, which reads a single choice and needs multi-PV. A
# player-scope runner cannot execute them, and running them through the
# wrong path would have reported eleven detectors as untested while
# claiming they passed.
#
# The bank's ranked list IS multi-PV, in the exact (score, move) shape
# MoveContext caches, so the context is SEEDED rather than re-searched:
# no engine, and the same evaluations every role saw.
# --------------------------------------------------------------------------
def move_scope_rate(corpus: "Corpus", detector_id: str) -> Dict[str, Any]:
    """How often one move detector fires over this actor's own choices."""
    import chess
    from services.detector_bus import MoveContext, run_move_detectors

    fires = evaluated = errors = 0
    skipped: Dict[str, int] = {}
    first_error = ""
    for rec in corpus.chosen:
        try:
            board = chess.Board(rec["fen"])
            mv = chess.Move.from_uci(rec["uci"])
        except Exception:
            continue
        if mv not in board.legal_moves:
            continue
        ctx = MoveContext(board=board, move=mv, phase=rec.get("phase",
                                                              "middlegame"),
                          row={"move": board.san(mv),
                               "cp_loss": rec.get("cp_loss", 0.0)})
        # seed multi-PV from the bank: (mover-relative score, move)
        seeded = []
        for r in rec["ranked"]:
            if r.get("cp") is None:
                continue
            try:
                seeded.append((float(max(-3000, min(3000, r["cp"]))),
                               chess.Move.from_uci(r["uci"])))
            except Exception:
                continue
        seeded.sort(key=lambda t: -t[0])
        ctx._cache["multipv"] = seeded or None

        out = run_move_detectors(ctx, only=[detector_id])
        evaluated += 1
        if detector_id in (out.get("errors") or {}):
            errors += 1
            if not first_error:
                first_error = str(out["errors"][detector_id])[:160]
        elif detector_id in (out.get("fired") or {}):
            fires += 1
        else:
            why = str((out.get("skipped") or {}).get(detector_id, ""))
            skipped[why] = skipped.get(why, 0) + 1
    return {"fires": fires, "evaluated": evaluated, "errors": errors,
            "rate": (fires / evaluated) if evaluated else None,
            "first_error": first_error,
            "top_skip_reason": (max(skipped.items(), key=lambda kv: kv[1])[0]
                                if skipped else "")}


# --------------------------------------------------------------------------
# Condition 9: projection.
#
# A preference must never arrive at a player as a weakness. The guard is
# not a string search over generated prose -- that would pass the day the
# wording changes -- but the authorisation gate itself: a style row must
# not be allowed to influence a plan or a training item, whatever any
# surface would like to say about it.
# --------------------------------------------------------------------------
def projection_check(detector_id: str) -> Dict[str, Any]:
    """Can this detector's verdict reach a surface that implies a fault?"""
    from services import detector_quality as dq
    from services.detector_bus import registry

    spec = registry().get(detector_id)
    if spec is None:
        return {"detector_id": detector_id, "checked": False,
                "why": "not registered"}
    qid = spec.quality_id
    out = {"detector_id": detector_id, "quality_id": qid, "checked": True}
    for surface in ("plan", "caption"):
        try:
            out["can_influence_" + surface] = bool(
                dq.can_influence(qid, surface))
        except Exception as exc:                               # noqa: BLE001
            out["can_influence_" + surface] = None
            out["error"] = str(exc)[:120]
    # A preference reaching a PLAN is semantic drift: a plan is a thing
    # to fix, and aggressive is not wrong.
    out["safe_for_a_preference"] = (
        out.get("can_influence_plan") is False)
    return out


# --------------------------------------------------------------------------
# A rate difference, judged by a test rather than by a chosen ratio.
#
# The first version of the move-scope bar required the actor's fire rate
# to be 3x the control's AND 3pp above it. Both numbers were invented,
# which is the one thing Mohit has told me never to do, and they were
# also wrong: CG-06-01's actor fired on 46.8% against a 20.7% baseline --
# obviously detected -- and failed the 3x test.
#
# So the bar is a two-proportion test. The question a detection test asks
# is "did it notice", and significance answers exactly that. Whether a
# difference MATTERS is a separate gate and a separate argument.
# --------------------------------------------------------------------------
def two_proportion_p(k1: int, n1: int, k2: int, n2: int) -> Optional[float]:
    """One-sided p for p1 > p2, normal approximation with continuity.

    Returns None when either arm is empty, because a test on no data is
    not a result.
    """
    if n1 <= 0 or n2 <= 0:
        return None
    p1, p2 = k1 / n1, k2 / n2
    pool = (k1 + k2) / (n1 + n2)
    if pool <= 0 or pool >= 1:
        return None
    se = math.sqrt(pool * (1 - pool) * (1 / n1 + 1 / n2))
    if se <= 0:
        return None
    diff = (p1 - p2)
    cc = 0.5 * (1 / n1 + 1 / n2)
    z = (diff - cc) / se if diff > 0 else (diff + cc) / se
    # upper-tail of the standard normal
    return 0.5 * math.erfc(z / math.sqrt(2.0))


# --------------------------------------------------------------------------
# The evidence floor, MEASURED.
#
# "Too little evidence to support a claim" needs a number, and I am not
# allowed to choose one. So it is measured the only honest way: run the
# HEALTHY control -- a clean 2% player with no behaviour at all -- at
# falling sample sizes across many seeds, and count how often the
# detector fires on him anyway. The smallest sample where that false
# alarm rate stays at or below `alpha` is the floor.
#
# Below the floor the detector is reading noise. That is a property of
# the detector, not a preference of mine, and it is the number the
# insufficient-evidence role should be set from.
# --------------------------------------------------------------------------
def measure_evidence_floor(bank, detector_id: str, scope: str,
                           ladder: Sequence[int], seeds: int = 12,
                           alpha: float = 0.05,
                           judge=None) -> Dict[str, Any]:
    """False alarms on a clean player, by sample size. No behaviour injected."""
    out: Dict[str, Any] = {"detector_id": detector_id, "scope": scope,
                           "alpha": alpha, "seeds": seeds, "ladder": {}}
    floor = None
    for n in ladder:
        fires = evaluated = 0
        for k in range(seeds):
            dials = (Dials(base_error=0.02, base_seconds=25.0,
                           max_decisions=n) if scope == "move"
                     else Dials(base_error=0.02, base_seconds=25.0,
                                max_games=n))
            actor = Actor(key="floor_%s_%d_%d" % (detector_id, n, k),
                          role=ControlRole.HEALTHY_CONTROL, dials=dials)
            c = synthesize(bank, actor, 0.02,
                           n_games=(400 if scope == "move" else n),
                           seed=1000 + k)
            fired = judge(c) if judge else None
            if fired is None:
                continue
            evaluated += 1
            fires += 1 if fired else 0
        rate = (fires / evaluated) if evaluated else None
        out["ladder"][str(n)] = {"false_alarms": fires,
                                 "evaluated": evaluated, "rate": rate}
        if rate is not None and rate <= alpha and floor is None:
            floor = n
    out["floor"] = floor
    out["note"] = ("the smallest sample where a clean player triggers it "
                   "no more than %.0f%% of the time; below this the "
                   "detector is reading noise" % (100 * alpha))
    return out


# --------------------------------------------------------------------------
# Independence WITHIN a corpus, which comparability cannot see.
#
# comparability() compares each factor's distribution ACROSS roles, and
# every role replays the same trunks, so a factor that is a function of
# another is identical in all of them and passes. That is exactly how an
# empty slice got through: all forty first-in-session games were bullet,
# so "first in session" and "bullet" were one slice, and the detector
# that compares them had nothing in one arm.
#
# This asks a different question: inside ONE corpus, is any pair of
# contextual factors perfectly predictable from the other?
# --------------------------------------------------------------------------
#: Which game-level factor each slice key reads. A collapsed pair only
#: spoils a row that slices on one of the factors in it, so the check
#: needs this to tell a real block from an irrelevant one.
SLICE_FACTOR = {
    "opponent_stronger": "rating_band", "opponent_weaker": "rating_band",
    "opponent_even": "rating_band",
    "as_white": "user_color", "as_black": "user_color",
    "tc_bullet": "time_control", "tc_blitz": "time_control",
    "tc_rapid": "time_control", "tc_classical": "time_control",
    "in_a_won_game": "result", "in_a_lost_game": "result",
    "after_loss_streak": "result", "after_win_streak": "result",
    "not_after_loss": "result", "not_after_win": "result",
    "no_streak": "result",
    "first_in_session": "first_in_session",
    "late_in_session": "first_in_session",
    "early_in_session": "first_in_session",
    "in_long_session": "long_session",
    "in_short_session": "long_session",
}


def factors_of(slice_key: Optional[str],
               baseline_key: Optional[str]) -> Set[str]:
    """The game-level factors a row actually slices on. Everything else is
    a move-level or session-level read and cannot be spoiled by a
    game-factor pair collapsing."""
    out: Set[str] = set()
    for k in (slice_key, baseline_key):
        if k and k in SLICE_FACTOR:
            out.add(SLICE_FACTOR[k])
    return out


def factor_independence(corpus: "Corpus",
                        factors: Optional[Set[str]] = None) -> Dict[str, Any]:
    """Pairs of game-level factors that determine each other.

    `factors` names the ones THIS ROW slices on. Without it every pair is
    reported, and that is how 25 of 36 rows came back blocked on one
    sweep: the healthy control wins nearly every game by construction, so
    `result` is near-constant in his corpus, so colour, format and
    session length each collapse onto it -- and not one of the rows
    blocked that way slices on colour, format or result. A guard that
    stops a row over a pair the row never reads is a silence, which is
    the thing it was written to prevent.
    """
    pd = corpus.player_data
    games = list(pd.games.values())
    if not games:
        return {"checked": False, "why": "no games"}

    def band(g):
        gap = g.rating_gap or 0
        return "stronger" if gap >= 150 else ("weaker" if gap <= -150
                                              else "even")

    FACTORS = {
        "time_control": lambda g: g.time_control,
        "user_color": lambda g: g.user_color,
        "rating_band": band,
        "first_in_session": lambda g: (g.index_in_session == 0),
        "long_session": lambda g: ((g.session_size or 0) >= 12),
        "result": lambda g: g.result,
    }
    names = sorted(FACTORS)
    # What actually emptied the arm was narrower than a functional
    # dependency, and my first version of this check missed it. All forty
    # first-in-session games were bullet, but plenty of NON-first games
    # were bullet too -- so neither factor is a function of the other,
    # and "does A determine B" came back False.
    #
    # The condition that matters: is any VALUE of one factor confined to
    # a single value of another, while that other factor varies overall?
    # A detector slicing on that value, while holding the other fixed,
    # then has one arm with nothing in it.
    #
    # A factor with one value overall is skipped: a constant is not a
    # correlation, it is an absence, and treating it as one made this
    # check report eight pairs on a fixture that had one real problem.
    spread = {n: {FACTORS[n](g) for g in games} for n in names}
    varying = [n for n in names if len(spread[n]) > 1]
    collapsed = []
    for a in varying:
        for b in varying:
            if a == b:
                continue
            for va in sorted(spread[a], key=str):
                subset = {FACTORS[b](g) for g in games
                          if FACTORS[a](g) == va}
                n_games = sum(1 for g in games if FACTORS[a](g) == va)
                if len(subset) == 1 and n_games >= 5:
                    relevant = (factors is None
                                or a in factors or b in factors)
                    collapsed.append({
                        "slice": "%s=%s" % (a, va),
                        "confined_to": "%s=%s" % (b, list(subset)[0]),
                        "games": n_games,
                        "relevant_to_this_row": relevant,
                        "why_it_matters":
                            "every game in this slice has the same %s, so "
                            "a detector that slices on it while holding "
                            "%s fixed loses one arm entirely" % (b, b),
                    })
    blocking = [c for c in collapsed if c["relevant_to_this_row"]]
    return {"checked": True, "games": len(games),
            "row_factors": sorted(factors) if factors else None,
            "collapsed_pairs": blocking,
            "collapsed_pairs_elsewhere_in_the_corpus":
                [c for c in collapsed if not c["relevant_to_this_row"]],
            "independent": not blocking}
