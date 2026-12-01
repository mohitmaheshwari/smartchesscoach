"""Five rows that were waived for a reason that was not true.

Mohit asked what the unbuilt detectors need from him. Checking prod to
answer honestly showed that five of them needed nothing at all: I had
waived them as "blocked on a named prerequisite", and the prerequisite
was already in the database.

  CG-04-03 Revenge-queue pattern    needs the gap between games
  CG-04-04 Possible tilt episode    needs that gap plus quality
  CG-04-13 Time-of-day performance  needs the local hour
  CG-04-15 Abandonment pattern      needs the termination
  CG-18-11 Flagging vulnerability   needs the termination

Measured on prod 2026-12-01 over 26,476 games: `played_at_utc` on 100%,
`termination` on 99.0% and carrying real values -- resignation 11,754,
checkmate 7,920, timeout 3,512, abandonment 1,982, draw_agreement 215.
Nothing was missing. The waiver reason was a generic string I had
applied without checking, which is worse than a specific wrong one
because it reads as though somebody looked.

WHY THESE ARE NOT CONDITIONED-RATE ROWS. Three of the five condition on
a GAME-level fact -- how the game ended, when it was played, how long
after the last one -- and the conditioned-rate engine's metrics are
functions of a move list. Counting games through their moves would make
the denominator the number of decisions in those games, which is not
the number of games, so the rate would be wrong in a way nothing would
flag. These compute their own denominators and say what they are.

Each returns numbers and a plain reason, or skips. None of them claims a
mental state: the names the catalogue gives two of these are "possible"
and "potentially" on purpose, and the payloads say behaviour only.
"""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

from services.detector_bus import DetectorSpec, PlayerContext, register

__all__ = ["ROWS"]

#: A requeue faster than this share of the player's own median gap counts
#: as unusually fast. Relative to HIM, never an absolute number of
#: seconds: a bullet player's normal gap is not a classical player's.
FAST_REQUEUE_FRACTION = 0.5
#: Hour (local, as stored) from which "late" begins.
LATE_HOUR = 22
#: Nothing is reported below this many games in either arm.
MIN_ARM = 8
ALPHA = 0.05


def _p_two_prop(k1: int, n1: int, k2: int, n2: int) -> Optional[float]:
    """One-sided p for p1 > p2. Normal approximation, continuity-corrected."""
    if n1 <= 0 or n2 <= 0:
        return None
    pool = (k1 + k2) / (n1 + n2)
    if pool <= 0 or pool >= 1:
        return None
    se = math.sqrt(pool * (1 - pool) * (1 / n1 + 1 / n2))
    if se <= 0:
        return None
    diff = k1 / n1 - k2 / n2
    cc = 0.5 * (1 / n1 + 1 / n2)
    z = (diff - cc) / se if diff > 0 else (diff + cc) / se
    return 0.5 * math.erfc(z / math.sqrt(2.0))


def _games(ctx: PlayerContext) -> List[Any]:
    pd = getattr(ctx, "player_data", None)
    if pd is None or not getattr(pd, "games", None):
        return []
    return list(pd.games.values())


def _moves_by_game(ctx: PlayerContext) -> Dict[str, List[Any]]:
    pd = getattr(ctx, "player_data", None)
    out: Dict[str, List[Any]] = {}
    for m in (getattr(pd, "moves", None) or []):
        out.setdefault(m.game_id, []).append(m)
    return out


def _hour(g) -> Optional[int]:
    v = getattr(g, "played_at", None)
    if not v:
        return None
    if isinstance(v, datetime):
        return v.hour
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).hour
    except Exception:
        return None


def _median(xs: Sequence[float]) -> Optional[float]:
    s = sorted(x for x in xs if x is not None)
    if not s:
        return None
    n = len(s)
    return s[n // 2] if n % 2 else 0.5 * (s[n // 2 - 1] + s[n // 2])


def _rate_report(name: str, k1: int, n1: int, k2: int, n2: int,
                 slice_label: str, base_label: str,
                 extra: Optional[Dict[str, Any]] = None
                 ) -> Optional[Dict[str, Any]]:
    """Fire only on a significant difference, with both arms shown."""
    if n1 < MIN_ARM or n2 < MIN_ARM:
        return {"_skipped": "not enough games: %d %s and %d %s, need %d each"
                            % (n1, slice_label, n2, base_label, MIN_ARM)}
    p = _p_two_prop(k1, n1, k2, n2)
    if p is None or p >= ALPHA:
        return None
    out = {
        "finding": name,
        "slice": {"label": slice_label, "hits": k1, "of": n1,
                  "rate_pct": round(100.0 * k1 / n1, 1)},
        "baseline": {"label": base_label, "hits": k2, "of": n2,
                     "rate_pct": round(100.0 * k2 / n2, 1)},
        "delta_pp": round(100.0 * (k1 / n1 - k2 / n2), 1),
        "p": p,
        "claim": "a behaviour pattern in the record, not a state of mind",
    }
    if extra:
        out.update(extra)
    return out


# ---------------------------------------------------------------- CG-04-03 --
def revenge_queue(ctx: PlayerContext) -> Optional[Dict[str, Any]]:
    """Unusually short gaps from a loss to the next game, against his own
    normal gap -- which is why the threshold is a fraction and not a
    number of seconds."""
    gs = _games(ctx)
    dated = [g for g in gs if getattr(g, "gap_before_minutes", None)
             is not None]
    if len(dated) < 2 * MIN_ARM:
        return {"_skipped": "only %d games carry a gap to the previous one, "
                            "need %d" % (len(dated), 2 * MIN_ARM)}
    order = sorted(dated, key=lambda g: str(getattr(g, "played_at", "")))

    # HIS NORMAL IS WHEN HE IS NOT REACTING TO A LOSS, so the threshold
    # comes from the gaps that follow a win or a draw only.
    #
    # It first used the overall median, which includes the post-loss gaps
    # -- so the baseline contained the very thing being measured. A
    # caricature who requeues fast after every loss and loses most games
    # had a median that WAS the fast gap, and the detector reported
    # nothing unusual: the behaviour disappeared precisely by becoming
    # his norm. Same contamination as a slice that is also its own
    # control.
    normal_gaps = []
    prev = None
    for g in order:
        if prev is not None and not getattr(prev, "lost", None):
            normal_gaps.append(g.gap_before_minutes)
        prev = g
    med = _median(normal_gaps)
    if med is None or med <= 0:
        return {"_skipped": "no usable gaps after a non-loss, so there is "
                            "nothing to call 'his normal': %d games follow "
                            "a win or draw" % len(normal_gaps)}
    cut = FAST_REQUEUE_FRACTION * med
    after_loss = after_other = 0
    fast_loss = fast_other = 0
    prev = None
    for g in order:
        if prev is not None:
            fast = g.gap_before_minutes < cut
            if getattr(prev, "lost", None):
                after_loss += 1
                fast_loss += 1 if fast else 0
            else:
                after_other += 1
                fast_other += 1 if fast else 0
        prev = g
    return _rate_report(
        "requeues faster after a loss", fast_loss, after_loss,
        fast_other, after_other, "games following a loss",
        "games following a win or draw",
        {"own_median_gap_minutes": round(med, 1),
         "fast_threshold_minutes": round(cut, 1),
         "note": "measured against his OWN median gap, so a bullet "
                 "player's normal pace is not treated as haste"})


# ---------------------------------------------------------------- CG-04-04 --
def tilt_episode(ctx: PlayerContext) -> Optional[Dict[str, Any]]:
    """Multi-signal only: a fast requeue after a loss AND worse play in
    the game that follows. Either alone is not the finding, which is what
    the clause says and why 'possible' stays in the name."""
    gs = _games(ctx)
    mbg = _moves_by_game(ctx)
    dated = [g for g in gs if getattr(g, "gap_before_minutes", None)
             is not None]
    if len(dated) < 2 * MIN_ARM or not mbg:
        return {"_skipped": "needs dated games and their decisions: %d "
                            "dated games, %d games with moves"
                            % (len(dated), len(mbg))}
    order = sorted(dated, key=lambda g: str(getattr(g, "played_at", "")))
    # The same correction as CG-04-03: his normal pace is measured on the
    # games that do NOT follow a loss.
    normal_gaps = []
    prev = None
    for g in order:
        if prev is not None and not getattr(prev, "lost", None):
            normal_gaps.append(g.gap_before_minutes)
        prev = g
    med = _median(normal_gaps)
    if med is None or med <= 0:
        return {"_skipped": "no usable gaps after a non-loss to measure his "
                            "normal pace against"}
    cut = FAST_REQUEUE_FRACTION * med

    def err(g):
        ms = [m for m in mbg.get(g.game_id, []) if m.cp_loss is not None]
        if not ms:
            return None, 0
        return sum(1 for m in ms if m.cp_loss >= 100), len(ms)

    k_ep = n_ep = k_rest = n_rest = 0
    episodes = 0
    prev = None
    for g in order:
        if prev is not None:
            k, n = err(g)
            if n:
                hot = (getattr(prev, "lost", None)
                       and g.gap_before_minutes < cut)
                if hot:
                    episodes += 1
                    k_ep += k
                    n_ep += n
                else:
                    k_rest += k
                    n_rest += n
        prev = g
    if episodes < 3:
        return {"_skipped": "only %d games follow a loss with an unusually "
                            "short gap, need 3 before calling it a repeated "
                            "pattern" % episodes}
    return _rate_report(
        "plays worse in the games he requeues fast into after a loss",
        k_ep, n_ep, k_rest, n_rest,
        "decisions in fast-requeued post-loss games",
        "his other decisions",
        {"episodes": episodes,
         "note": "both signals are required: a fast requeue alone and a "
                 "bad game alone are each excluded by the clause"})


# ---------------------------------------------------------------- CG-04-13 --
def time_of_day(ctx: PlayerContext) -> Optional[Dict[str, Any]]:
    gs = _games(ctx)
    mbg = _moves_by_game(ctx)
    k_late = n_late = k_early = n_early = 0
    late_games = early_games = 0
    for g in gs:
        h = _hour(g)
        if h is None:
            continue
        ms = [m for m in mbg.get(g.game_id, []) if m.cp_loss is not None]
        if not ms:
            continue
        k = sum(1 for m in ms if m.cp_loss >= 100)
        if h >= LATE_HOUR or h < 5:
            late_games += 1
            k_late += k
            n_late += len(ms)
        else:
            early_games += 1
            k_early += k
            n_early += len(ms)
    if late_games < MIN_ARM or early_games < MIN_ARM:
        return {"_skipped": "not enough games in both bands: %d late and "
                            "%d other, need %d each"
                            % (late_games, early_games, MIN_ARM)}
    return _rate_report(
        "plays worse late at night", k_late, n_late, k_early, n_early,
        "decisions from %02d:00 onward" % LATE_HOUR,
        "decisions earlier in the day",
        {"late_games": late_games, "other_games": early_games,
         "note": "the hour is as stored; no claim about his body clock"})


# ---------------------------------------------------------------- CG-04-15 --
def abandonment(ctx: PlayerContext) -> Optional[Dict[str, Any]]:
    """Abandoned games, counted over GAMES. The denominator is games, not
    decisions, which is why this is not a conditioned-rate row."""
    gs = [g for g in _games(ctx)
          if getattr(g, "termination", None) not in (None, "")]
    if len(gs) < 2 * MIN_ARM:
        return {"_skipped": "only %d games carry a termination, need %d"
                            % (len(gs), 2 * MIN_ARM)}
    ab = [g for g in gs
          if str(g.termination).lower() in ("abandonment", "abandoned",
                                            "disconnect", "disconnected")]
    if len(ab) < 3:
        return None
    # Is it concentrated where he is losing, or everywhere?
    lost_ab = sum(1 for g in ab if getattr(g, "lost", None))
    lost_all = sum(1 for g in gs if getattr(g, "lost", None))
    if lost_all < MIN_ARM:
        return {"_skipped": "not enough lost games to say where the "
                            "abandonments fall"}
    return {
        "finding": "abandons games rather than finishing them",
        "abandoned": len(ab), "of_games": len(gs),
        "rate_pct": round(100.0 * len(ab) / len(gs), 1),
        "of_which_he_was_losing": lost_ab,
        "claim": "confirmed terminations in the record, not an inference",
        "note": "counted over GAMES; a decision-level denominator would "
                "report a different and wrong number",
    }


# ---------------------------------------------------------------- CG-18-11 --
def flagging(ctx: PlayerContext) -> Optional[Dict[str, Any]]:
    """Lost on time, and whether it happens more in the longer formats --
    where a flag is harder to blame on the clock being short."""
    gs = [g for g in _games(ctx)
          if getattr(g, "termination", None) not in (None, "")]
    if len(gs) < 2 * MIN_ARM:
        return {"_skipped": "only %d games carry a termination, need %d"
                            % (len(gs), 2 * MIN_ARM)}
    def flagged(g):
        return str(getattr(g, "termination", "")).lower() in (
            "timeout", "time forfeit", "timevsinsufficient", "flag")
    fl = [g for g in gs if flagged(g)]
    if len(fl) < 3:
        return None
    SLOW = ("rapid", "classical", "daily")
    slow = [g for g in gs if str(getattr(g, "time_control", "")).lower()
            in SLOW]
    fast = [g for g in gs if g not in slow]
    extra: Dict[str, Any] = {}
    if len(slow) >= MIN_ARM and len(fast) >= MIN_ARM:
        ks = sum(1 for g in slow if flagged(g))
        kf = sum(1 for g in fast if flagged(g))
        extra["in_slow_formats_pct"] = round(100.0 * ks / len(slow), 1)
        extra["in_fast_formats_pct"] = round(100.0 * kf / len(fast), 1)
        extra["slow_vs_fast_p"] = _p_two_prop(ks, len(slow), kf, len(fast))
    return {
        "finding": "loses on time",
        "flagged": len(fl), "of_games": len(gs),
        "rate_pct": round(100.0 * len(fl) / len(gs), 1),
        "claim": "confirmed time losses in the record",
        "note": "counted over GAMES. The clause asks whether chances "
                "remained, which needs the final position and is not "
                "claimed here.",
        **extra,
    }


ROWS: Tuple[Tuple[str, str, str, Any], ...] = (
    ("CG-04-03", "Revenge-queue pattern", "behaviour:cg_04_03",
     revenge_queue),
    ("CG-04-04", "Possible tilt episode", "behaviour:cg_04_04",
     tilt_episode),
    ("CG-04-13", "Time-of-day performance", "behaviour:cg_04_13",
     time_of_day),
    ("CG-04-15", "Abandonment pattern", "behaviour:cg_04_15",
     abandonment),
    ("CG-18-11", "Flagging vulnerability", "behaviour:cg_18_11",
     flagging),
)

for _did, _name, _qid, _fn in ROWS:
    register(DetectorSpec(detector_id=_did, name=_name, quality_id=_qid,
                          fn=_fn, scope="player"))
