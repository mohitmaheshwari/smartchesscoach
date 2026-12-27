"""Build the Detector-to-Coaching Mapping Catalogue (523 rows).

WHAT IS COMPUTED AND WHAT IS WRITTEN BY HAND
--------------------------------------------
Every mechanical column is DERIVED here from the code and the existing data,
so the map cannot drift:

  catalogue      backend/data/detector_catalogue_v1.csv     id, skill, subskill
  bus + grade    scripts/build_detector_board.build()       registered, scope,
                                                            needs, grade,
                                                            reaches_player,
                                                            waiver blocker
  older path     docs/.../detector_reconciliation.csv       code refs, known
                                                            false positives
  surface        docs/.../detector_projection_matrix.csv    intended surface only
  outcomes       docs/.../detector_outcome_coverage.csv     the outcome split
                                                            (status NOT copied:
                                                            it is from 30 Nov)
  validation     services/detector_evidence.MEASUREMENTS    Lichess recall / FP
  reading pack   backend/data/detector_sentences.json
  probes         backend/data/probe_items.json
  assessments    data/assessment_row_contracts.py, services/micro_assessment.py
  curriculum     services/curriculum_map.curriculum_map()   ideas; topic key is
                                                            "lesson:<idea id>"
                                                            (answer_memory.py)
  practice       Lichess public puzzle file (CC0)           puzzles per theme
                                                            and rating band
  cohort fires   move_observations.detectors.fired          schema 27, pulled
                                                            15 Dec; S08 left out

The coaching judgement (causes, diagnostic method, teaching approach, what to
build, how improvement is shown) is AUTHORED, one row per detector, in
detector_coaching_authored.csv beside this file, and merged in. So is the
link from a detector to a curriculum idea where no mechanical link exists,
and the rule saying which fires are the student's own miss (POLARITY below).

Cell convention: a cell cites evidence, or starts with AUTHORED: (judgement,
written by hand), or PROPOSED: (content that does not exist yet), or is NONE.

Student data never enters this file or its outputs beyond S-ids, local G-ids
and counts. The cohort copy and the eval file are read in place and never
copied. Without --cohort the fire counts come from the cache file, so anyone
can rebuild the map without the student data.

Run (from the repo root):
  python docs/detector_programme/build_detector_coaching_map.py \
      [--cohort DIR --evals FILE] [--lichess FILE.csv.zst] [--log FILE]
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import os
import re
import statistics
import sys
from collections import Counter, defaultdict
from typing import Any, Dict, List, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
BACKEND = os.path.join(REPO, "backend")

OUT_CSV = os.path.join(HERE, "detector_coaching_map.csv")
AUTHORED = os.path.join(HERE, "detector_coaching_authored.csv")
FIRES_CACHE = os.path.join(HERE, "detector_coaching_fires.json")
LICHESS_CACHE = os.path.join(HERE, "detector_coaching_lichess_themes.json")

SCHEMA_NOTE = "fires as of move_observations schema 27 (cohort copy pulled 15 Dec 2026)"
LEFT_OUT = {"S08"}          # S08 is S01's second account: same games
COSTLY_CP = 100             # a miss that cost at least one pawn of eval
Z_BAR = 2.84                # two-sided 0.05 / 11 students (Bonferroni)
BANDS = ((0, 999, "<1000"), (1000, 1399, "1000-1399"),
         (1400, 1799, "1400-1799"), (1800, 9999, "1800+"))

COLUMNS = [
    "detector_id", "skill", "subskill", "event_group", "status",
    "possible_underlying_causes", "diagnostic_method", "teaching_intervention",
    "existing_content", "missing_content", "improvement_evidence",
    "fires_on_cohort_schema27", "board_check", "cohort_example", "prevention_power",
    "registered", "scope", "grade", "bus_reaches_player", "older_path_authorised", "curriculum_ideas",
    "lichess_supply", "validation", "intended_surface", "outcomes",
]

# ----------------------------------------------------------------- polarity
# AUTHORED. Which fires say the STUDENT missed, allowed or left something.
# A bus fire is often a plain fact about the position (a pin exists) or a
# good move (a threat answered); counting those as problems would make every
# player look weak at everything. Rules read only the stored payload, the
# row, and the stored engine best move.

ALWAYS_NEGATIVE = {
    # fire only on the student's own costly or unsafe move, by definition
    "CG-05-03", "CG-05-04", "CG-05-05", "CG-05-06", "CG-05-07", "CG-05-08",
    "CG-05-09", "CG-05-11", "CG-05-12", "CG-05-13",
    "CG-20-01", "CG-20-02", "CG-20-03", "CG-20-04", "CG-20-07", "CG-20-08",
    "CG-20-09", "CG-20-10", "CG-09-27", "CG-09-28", "CG-13-05", "CG-13-06",
}
CONCESSION_EVENTS = {"king_left_in_the_open_centre", "hole_created", "accepted",
                     "split", "shield_damaged", "irreversible"}


def is_negative(did: str, p: Dict[str, Any], fired: Dict[str, Any],
                best_uci: Optional[str]) -> Optional[bool]:
    """True: the student's own miss. False: not a miss. None: polarity unknown."""
    if did in ALWAYS_NEGATIVE:
        return True
    if p.get("outcome") in ("missed", "allowed", "lost"):
        return True
    if p.get("verdict") == "missed":
        return True
    for key in ("took", "took_it", "answered", "sound", "threat_resolved"):
        if p.get(key) is False:
            return True
    if p.get("still_hanging"):
        return True
    if p.get("side") == "missed" or p.get("threw_a_win") is True or p.get("left_undefended") is True:
        return True
    if p.get("event") in CONCESSION_EVENTS:
        return True
    if did in ("CG-07-03", "CG-07-08"):   # same moves as CG-13-07
        return (fired.get("CG-13-07") or {}).get("sound") is False
    if "pattern_id" in p and p.get("executing_move"):
        if p.get("on_played_move"):
            return False
        return bool(best_uci) and p["executing_move"] == best_uci
    if "pattern_id" in p:
        return False                     # a static fact about the board
    if any(k in p for k in ("outcome", "verdict", "took", "took_it", "answered",
                            "sound", "side", "event", "detected", "still_hanging")):
        return False
    return None


# ------------------------------------------------------------------ helpers

def _csv(path: str) -> List[Dict[str, str]]:
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def _z(x1: int, n1: int, x2: int, n2: int) -> float:
    if n1 == 0 or n2 == 0:
        return 0.0
    p = (x1 + x2) / (n1 + n2)
    se = math.sqrt(p * (1 - p) * (1 / n1 + 1 / n2)) if 0 < p < 1 else 0
    return ((x1 / n1) - (x2 / n2)) / se if se else 0.0


def _mde(p: float, n1: int, n2: int) -> float:
    """Smallest difference in rate one student vs the rest could show
    (two-sided Bonferroni bar, 80% power)."""
    if n1 == 0 or n2 == 0 or not 0 < p < 1:
        return float("nan")
    return (Z_BAR + 0.84) * math.sqrt(p * (1 - p) * (1 / n1 + 1 / n2))


# curriculum theme ids whose Lichess name is not the id without underscores
LICHESS_ALIAS = {"mate_in_one": "matein1", "mate_in_two": "matein2", "x_ray": "xrayattack"}


def _snake_to_lichess(theme: str) -> str:
    return LICHESS_ALIAS.get(theme, theme.replace("_", "").lower())



# ------------------------------------------------------------ board checks
# Every cohort example is checked on the board before it is shown: the
# detector's claim is re-tested with python-chess (exchanges counted by a
# swap routine, never by eye), and with --engine the stored best move must
# beat the played move by COSTLY_CP at ENGINE_DEPTH. An example that fails
# is logged and the next candidate is tried.

ENGINE_DEPTH = 14
VAL = {1: 100, 2: 300, 3: 300, 4: 500, 5: 900, 6: 20000}


def _see(board, sq) -> int:
    """What the side to move gains by the best capture sequence on sq."""
    import chess
    caps = [m for m in board.legal_moves if m.to_square == sq and board.is_capture(m)
            and not board.is_en_passant(m) and m.promotion in (None, chess.QUEEN)]
    victim = board.piece_at(sq)
    if not caps or victim is None:
        return 0
    m = min(caps, key=lambda mv: VAL[board.piece_type_at(mv.from_square)])
    after = board.copy(stack=False)
    after.push(m)
    return max(0, VAL[victim.piece_type] - _see(after, sq))


def _gain(board, move) -> int:
    """Material the mover nets by playing move, after the best recaptures."""
    victim = board.piece_at(move.to_square)
    after = board.copy(stack=False)
    after.push(move)
    return (VAL[victim.piece_type] if victim else 0) - _see(after, move.to_square)


def _sq(s):
    import chess
    return chess.parse_square(s["square"] if isinstance(s, dict) else s)


def board_check(did: str, p: Dict[str, Any], fen: str, played_uci: str,
                best_uci: Optional[str]) -> (bool, str):
    import chess
    before = chess.Board(fen)
    played = chess.Move.from_uci(played_uci)
    if played not in before.legal_moves:
        return False, "played move not legal on the stored board"
    mover = before.turn
    after = before.copy(stack=False)
    after.push(played)
    best = chess.Move.from_uci(best_uci) if best_uci else None
    if best is not None and best not in before.legal_moves:
        return False, "stored best move not legal"
    if did in ("CG-20-01", "CG-20-02", "CG-07-02"):
        sqs = p.get("left_hanging") or p.get("still_hanging") or []
        hits = [s for s in sqs if (pc := after.piece_at(_sq(s))) and pc.color == mover and _see(after, _sq(s)) > 0]
        return (bool(hits), "opponent wins material on %s (swap count)" % hits if hits else
                "no square in %s loses material by the swap count" % sqs)
    if did in ("CG-05-03", "CG-05-11"):
        sqs = [s for s in (p.get("loose") or [])]
        hits = [chess.square_name(_sq(s)) for s in sqs
                if (pc := after.piece_at(_sq(s))) and pc.color == mover and not after.attackers(mover, _sq(s))]
        return (bool(hits), "no defender on %s after the move" % hits if hits else "every listed piece still defended")
    if did in ("CG-07-03", "CG-07-08", "CG-13-07"):
        g = _see(after, played.to_square)
        return (g > 0, "opponent nets %d cp on %s by the swap count" % (g, chess.square_name(played.to_square)))
    if did in ("CG-07-07", "CG-20-03"):
        cap = chess.Move.from_uci(p.get("capture_available") or p.get("available"))
        if cap not in before.legal_moves:
            return False, "listed capture not legal"
        g = _gain(before, cap)
        return (g > 0, "capture %s nets %d cp by the swap count" % (cap.uci(), g))
    if did == "CG-13-16":
        t = chess.Move.from_uci(p["threat_before"])
        if t not in after.legal_moves:
            return False, "threat move not legal after the student's move"
        g = _gain(after, t)
        return (g > 0, "threat %s still nets %d cp after the move" % (t.uci(), g))
    if did == "CG-20-08":
        r = chess.Move.from_uci(p["refutation"])
        if r not in after.legal_moves:
            return False, "refutation not legal"
        g, chk = _gain(after, r), after.gives_check(r)
        return (g > 0 or chk, "reply %s nets %d cp%s" % (r.uci(), g, ", gives check" if chk else ""))
    if did in ("CG-20-09", "CG-20-10"):
        wins = [m.uci() for m in after.legal_moves if after.is_capture(m) and _gain(after, m) > 0]
        return (not wins, "no single capture wins material" if not wins else "capture %s wins material" % wins)
    if did == "CG-05-12":
        bf = before.is_capture(best) or before.gives_check(best)
        pf = before.is_capture(played) or before.gives_check(played)
        return (bf and not pf, "best %s forcing=%s, played forcing=%s" % (best.uci(), bf, pf))
    if did.startswith("CG-05-") and best is not None:
        from services.missed_kind import describe_miss
        axis = (p.get("axis") or "")
        mk = describe_miss(before, played, best_uci, 1000)
        ok = bool(mk and axis and getattr(mk, axis))
        return ok, "best %s has %s=%s on the board" % (best.uci(), axis, ok)
    if p.get("executing_move"):
        return (chess.Move.from_uci(p["executing_move"]) in before.legal_moves, "pattern move legal")
    return True, "no board rule for this row; engine check only"


INDEPENDENT_RULES = {"CG-20-01", "CG-20-02", "CG-07-02", "CG-05-03", "CG-05-11", "CG-07-03", "CG-07-08",
                     "CG-13-07", "CG-07-07", "CG-20-03", "CG-13-16", "CG-20-08", "CG-20-09", "CG-20-10", "CG-05-12"}


def board_rule_kind(did: str) -> str:
    if did in INDEPENDENT_RULES:
        return "independent swap-count rule"
    if did.startswith("CG-05-"):
        return "same function as the detector (missed_kind.describe_miss); engine check is the independent part"
    return "no board rule; legality and engine only"


def engine_gap(engine, fen: str, played_uci: str, best_uci: str) -> Optional[int]:
    import chess
    import chess.engine
    b = chess.Board(fen)
    out = []
    for u in (best_uci, played_uci):
        info = engine.analyse(b, chess.engine.Limit(depth=ENGINE_DEPTH), root_moves=[chess.Move.from_uci(u)])
        out.append(info["score"].pov(b.turn).score(mate_score=10000))
    return out[0] - out[1]


# ------------------------------------------------- category templates
# AUTHORED, short. For rows with no hand-written cells (registered but never
# seen on the cohort, or waived): one line per catalogue category. On a
# waived row they are PROPOSED, since there is no detector behind them.
BEHAVIOUR_NOTE = ("These are things the coach checks across many games, never words shown to a student "
                  "(detector_sentences.json: a catalogue name states a motive).")
CATEGORY = {
    "Advantage conversion and survival": ("whether a won or lost position changed result, and on which move", "conversion practice from the student's own won positions; endgame skills", "share of winning positions converted, per game state"),
    "Attack and defense": ("king-zone attackers and defenders, threats answered or not, on the moves that cost", "steps:threats; theme:defensive_move; mate themes", "threats answered share; costly king-safety misses per game"),
    "Attention and board awareness": ("the kind of best move missed, against the student's own other chances (BLIND_SPOTS method)", "the matching line or habit lesson", "miss rate on that kind of chance, about 90 games per student to see"),
    "Beginner and fundamental skills": ("the rule or habit the move broke", "steps classes (first_steps_classes.json)", "steps topic states in answer memory"),
    "Calculation": ("the depth of the refuting line and whether its first move was forcing; needs multi-PV for most rows", "blunder check one move deeper; forcing-move scan", "costly multi-move misses per game"),
    "Checkmate patterns": ("whether the student missed or allowed the mate, and its depth", "mate themes in curriculum_map; Lichess mate themes", "missed and allowed mates per game; lesson topic states"),
    "Composite profiles (multi-signal only)": ("only the input rows' own evidence; no production caller found for composites. " + BEHAVIOUR_NOTE, "NONE: a profile is not a lesson; teach the input rows", "the input rows' outcomes"),
    "Confidence and opponent-dependent behavior": ("error rate in a slice (opponent stronger, weaker, equal) against the student's own baseline, with the MDE. " + BEHAVIOUR_NOTE, "NONE as a lesson; the coach uses it to choose when to give a lesson", "the slice gap closing, measured with its MDE"),
    "Context-specific performance (observations, not diagnoses)": ("a rate in one context against the student's own baseline; an observation, not a cause", "NONE as a lesson; it tells the coach where to look", "the gap closing, with its MDE"),
    "Endgame skills": ("the endgame type and whether the student's move changed the result (tablebase for five men or fewer)", "skill:endgame_* lessons in curriculum_map", "endgame skill topic states; results kept in those endgames"),
    "Impulsiveness and patience": ("time spent per move and the move's cost, per move only (the time tendency is not supported). " + BEHAVIOUR_NOTE, "steps:before_you_move", "costly fast moves per game, as a per-move fact"),
    "Judgment": ("the engine's view of the alternatives the student rejected; needs multi-PV", "no curriculum idea exists", "not defined yet"),
    "Middlegame positional skills": ("the structure or piece-placement fact on the costly moves", "concept ideas (IQP, minority attack, prophylaxis) from rating 1500", "costly positional moves per game"),
    "Mistake signatures": ("the refutation shape and the swap count on the costly move", "the steps habits (captures, threats, loose pieces, before you move)", "costly misses of that signature per game"),
    "Openings": ("the move where the student left known lines and its cost", "opening skills in curriculum_map (24 openings)", "opening topic states; cost in the first moves"),
    "Planning and adaptability": ("whether the moves followed one plan; needs a plan model that does not exist", "no curriculum idea exists", "not defined yet"),
    "Pressure handling and resilience": ("error rate after a setback against the student's own baseline, with the MDE. " + BEHAVIOUR_NOTE, "NONE as a lesson; the coach chooses timing and tone", "the gap closing, with its MDE"),
    "Rating and development": ("rating history and games over time", "NONE as a lesson", "rating and costly-miss trends with their power"),
    "Risk-taking and playing personality": ("the move type the student prefers against the engine's alternatives. " + BEHAVIOUR_NOTE, "NONE as a lesson", "not defined yet"),
    "Self-awareness and metacognition": ("the student's own answers (probes, reflection) against what the games show", "probe sessions (EXERCISE evidence)", "the gap between answers and games"),
    "Tactical motifs: each has recognition, execution, prevention and retention outcomes": ("whether the motif's move was the engine best and the student played it", "theme drills in curriculum_map; Lichess themes", "the four outcomes on the theme topic"),
    "Tilt, consistency and session behavior": ("error rate by session position and after losses, against the student's own baseline, with the MDE. " + BEHAVIOUR_NOTE, "NONE as a lesson; the coach chooses when to suggest a break", "the gap closing, with its MDE"),
    "Time management": ("time per move, per move only: the time-pressure tendency and the trace-back are not supported (TIME_CONTEXT report)", "NONE until the per-move fact is validated", "per-move time facts only"),
    "Training effectiveness": ("answer memory states over time (answer_memory.py:799) against later games", "NONE: it measures the teaching itself", "the six states moving on taught topics"),
}
P_BAR = 0.05 / (58 * 11)   # player rows x students, Bonferroni

# ------------------------------------------------------------- cohort fires

def cohort_fires(cohort: str, evals_path: str, engine_path: Optional[str] = None,
                 example_log: Optional[str] = None) -> Dict[str, Any]:
    if BACKEND not in sys.path:
        sys.path.insert(0, BACKEND)
    with open(os.path.join(cohort, "move_observations.json"), encoding="utf-8") as fh:
        mo = json.load(fh)
    best = {}
    with open(evals_path, encoding="utf-8") as fh:
        for e in json.load(fh):
            best[(e["user_id"], e["game_id"], e["move_number"])] = (e.get("best_move_uci"), e.get("best_move"))
    moves = Counter()
    games = defaultdict(set)
    fires = defaultdict(Counter)        # did -> student -> all fires
    neg = defaultdict(Counter)          # did -> student -> costly negative fires
    neg_any = defaultdict(Counter)      # did -> student -> negative fires
    unknown = Counter()
    skipped = defaultdict(Counter)
    candidates = defaultdict(list)
    for d in mo:
        u = d["user_id"]
        if u in LEFT_OUT:
            continue
        moves[u] += 1
        games[u].add(d["game_id"])
        for sdid, why in ((d.get("detectors") or {}).get("skipped") or {}).items():
            skipped[sdid][why] += 1
        fired = (d.get("detectors") or {}).get("fired") or {}
        b_uci, b_san = best.get((u, d["game_id"], d["move_number"]), (None, None))
        cp = d.get("cp_loss") or 0
        for did, p in fired.items():
            fires[did][u] += 1
            pol = is_negative(did, p, fired, b_uci)
            if pol is None:
                unknown[did] += 1
                continue
            if not pol:
                continue
            neg_any[did][u] += 1
            if cp >= COSTLY_CP:
                neg[did][u] += 1
                candidates[did].append((abs(cp - 300), u, d, p, b_uci, b_san))
    # how often the claim holds on the board, over every costly-miss fire
    board_rate = {}
    for did, cands in candidates.items():
        ok_n = 0
        for _, u, d, p, b_uci, b_san in cands:
            try:
                ok_n += bool(board_check(did, p, d["fen_before"], d["move_uci"], b_uci)[0])
            except Exception:                                 # noqa: BLE001
                pass
        board_rate[did] = (ok_n, len(cands))
    # a typical costly miss (closest to 300 cp, not a mate-score outlier),
    # checked on the board and, with an engine, by the engine
    example: Dict[str, Any] = {}
    log = []
    engine = None
    if engine_path:
        import chess.engine
        engine = chess.engine.SimpleEngine.popen_uci(engine_path)
    try:
        for did in sorted(candidates):
            for _, u, d, p, b_uci, b_san in sorted(candidates[did], key=lambda c: c[0])[:25]:
                tag = "%s %s %s move %s %s (engine best %s, stored cp %s)" % (
                    did, u, d["game_id"], d["move_number"], d.get("move_san"), b_san, d.get("cp_loss"))
                try:
                    ok, why = board_check(did, p, d["fen_before"], d["move_uci"], b_uci)
                except Exception as exc:                      # noqa: BLE001
                    ok, why = False, "check raised %s" % exc
                if ok and engine is not None and b_uci:
                    gap = engine_gap(engine, d["fen_before"], d["move_uci"], b_uci)
                    ok = gap is not None and gap >= COSTLY_CP
                    why += "; engine d%d gap %s" % (ENGINE_DEPTH, gap)
                log.append("%s  %s  %s" % ("PASS" if ok else "FAIL", tag, why))
                if ok:
                    example[did] = {"student": u, "game": d["game_id"], "move_number": d["move_number"],
                                    "played": d.get("move_san"), "best": b_san, "cp_loss": d.get("cp_loss"),
                                    "phase": d.get("phase"), "checked": why}
                    break
            else:
                log.append("NONE  %s  no candidate passed the board check" % did)
    finally:
        if engine is not None:
            engine.quit()
    if example_log:
        with open(example_log, "w", encoding="utf-8") as fh:
            fh.write("\n".join(log) + "\n")
    students = sorted(moves)
    out = {"note": SCHEMA_NOTE, "students": students,
           "moves": dict(moves), "games": {u: len(games[u]) for u in students},
           "costly_cp": COSTLY_CP, "detectors": {},
           "skipped": {did: dict(c) for did, c in skipped.items()}}
    tot_moves = sum(moves.values())
    for did in fires:
        n_neg = sum(neg[did].values())
        per = {}
        for u in students:
            x1, n1 = neg[did][u], moves[u]
            x2, n2 = n_neg - x1, tot_moves - n1
            per[u] = {"fires": fires[did][u], "negative": neg_any[did][u],
                      "costly_negative": x1,
                      "per_game": round(x1 / max(1, len(games[u])), 3),
                      "z_vs_rest": round(_z(x1, n1, x2, n2), 2)}
        p = n_neg / tot_moves if tot_moves else 0
        mdes = [_mde(p, moves[u], tot_moves - moves[u]) for u in students]
        mdes = [m for m in mdes if not math.isnan(m)]
        out["detectors"][did] = {
            "fires": sum(fires[did].values()),
            "students_firing": sum(1 for u in students if fires[did][u]),
            "costly_negative": n_neg,
            "students_costly_negative_2plus": sum(1 for u in students if neg[did][u] >= 2),
            "median_per_game": round(statistics.median(per[u]["per_game"] for u in students), 3),
            "polarity_unknown": unknown[did],
            "cohort_rate_per_move": round(p, 4),
            "mde_per_student_points": (round(100 * statistics.median(mdes), 1) if mdes else None),
            "students_above_bar": [u for u in students if per[u]["z_vs_rest"] >= Z_BAR],
            "per_student": per,
            "example": example.get(did),
            "board_check": ({"pass": board_rate[did][0], "of": board_rate[did][1], "rule": board_rule_kind(did)}
                            if did in board_rate else None),
        }
    return out


# ------------------------------------------------------------ lichess supply

def lichess_themes(path: str) -> Dict[str, Dict[str, int]]:
    import zstandard  # noqa: local tool, only needed to refresh the cache
    counts: Dict[str, Counter] = defaultdict(Counter)
    with open(path, "rb") as fh:
        reader = io.TextIOWrapper(zstandard.ZstdDecompressor().stream_reader(fh), encoding="utf-8")
        rows = csv.reader(reader)
        head = next(rows)
        ri, ti = head.index("Rating"), head.index("Themes")
        for r in rows:
            try:
                rating = int(r[ri])
            except (ValueError, IndexError):
                continue
            band = next(b[2] for b in BANDS if b[0] <= rating <= b[1])
            for t in r[ti].split():
                counts[t.lower()][band] += 1
    return {t: dict(c) for t, c in counts.items()}


# --------------------------------------------------------------------- main

def _cell(*parts: str) -> str:
    parts = [p for p in parts if p]
    return " | ".join(parts) if parts else "NONE"


def build(args) -> List[Dict[str, str]]:
    sys.path.insert(0, BACKEND)
    os.chdir(BACKEND)
    from scripts.build_detector_board import build as board_build
    from services.curriculum_map import curriculum_map
    from services.detector_evidence import MEASUREMENTS
    from services import detector_quality as dq

    board = {d["id"]: d for d in board_build(BACKEND, os.path.join(BACKEND, "data", "detector_board.json"))["detectors"]}
    catalogue = _csv(os.path.join(BACKEND, "data", "detector_catalogue_v1.csv"))
    recon = defaultdict(list)
    for r in _csv(os.path.join(HERE, "detector_reconciliation.csv")):
        for cid in r["canonical_ids"].split():
            recon[cid].append(r)
    surface = {r["canonical_id"]: r["intended_projection"]
               for r in _csv(os.path.join(HERE, "detector_projection_matrix.csv"))}
    outcomes = defaultdict(list)
    for r in _csv(os.path.join(HERE, "detector_outcome_coverage.csv")):
        outcomes[r["canonical_id"]].append(r["outcome"])
    meas = defaultdict(list)
    for m in MEASUREMENTS:
        meas[m.detector_id].append(m)
    with open(os.path.join(BACKEND, "data", "detector_sentences.json"), encoding="utf-8") as fh:
        sentences = json.load(fh)["sentences"]
    with open(os.path.join(BACKEND, "data", "probe_items.json"), encoding="utf-8") as fh:
        probes = Counter(r for it in json.load(fh)["items"] for r in it["row_ids"])
    contract_ids = set()
    for f in ("data/assessment_row_contracts.py", "services/micro_assessment.py"):
        with open(os.path.join(BACKEND, f), encoding="utf-8") as fh:
            contract_ids |= set(re.findall(r"CG-\d\d-\d\d", fh.read()))
    ideas = curriculum_map()
    idea_ids = set(ideas)
    lichess_by_snake = {}
    if os.path.exists(LICHESS_CACHE):
        with open(LICHESS_CACHE, encoding="utf-8") as fh:
            lich = json.load(fh)
        for iid in idea_ids:
            if iid.startswith("theme:"):
                key = _snake_to_lichess(iid.split(":", 1)[1])
                if key in lich:
                    lichess_by_snake[iid] = lich[key]
    with open(FIRES_CACHE, encoding="utf-8") as fh:
        fires = json.load(fh)
    player = {}
    pf_path = os.path.join(HERE, "detector_coaching_player_fires.json")
    if os.path.exists(pf_path):
        with open(pf_path, encoding="utf-8") as fh:
            player = json.load(fh)["detectors"]
    authored = {}
    if os.path.exists(AUTHORED):
        authored = {r["detector_id"]: r for r in _csv(AUTHORED)}

    # mechanical bridges: concept skill ids, and Lichess-validated themes
    concept_bridge = defaultdict(set)
    for cid, rows in recon.items():
        for r in rows:
            if r["registry_id"].startswith("concept:"):
                sk = "skill:" + r["registry_id"].split(":", 1)[1]
                if sk in idea_ids:
                    concept_bridge[cid].add(sk)
    theme_bridge = defaultdict(set)
    for cid, ms in meas.items():
        for m in ms:
            lab = m.label_set.split(":", 1)[-1].split(" ")[0].lower()
            for iid in idea_ids:
                if iid.startswith("theme:") and _snake_to_lichess(iid.split(":", 1)[1]) == lab:
                    theme_bridge[cid].add(iid)

    out = []
    for row in catalogue:
        did = row["detector_id"]
        b = board.get(did, {})
        a = authored.get(did, {})
        registered = b.get("status") != "WAIVED"
        f = fires["detectors"].get(did)
        mech_ideas = sorted(concept_bridge[did] | theme_bridge[did])
        auth_ideas = [i for i in (a.get("curriculum_ideas") or "").split(";") if i.strip()]
        bad = [i for i in auth_ideas if i not in idea_ids]
        if bad:
            raise SystemExit("%s: authored idea not in curriculum_map: %s" % (did, bad))
        all_ideas = sorted(set(mech_ideas) | set(auth_ideas))

        # existing content: only what a student can reach, or partly with why
        ex = []
        if b.get("reaches_player"):
            ex.append("game review sentence: services/detector_bus_moments.py bus_claim (board reaches_player)")
        # the older (non-bus) path: a caller existed on 30 Nov (reconciliation)
        # AND the gate authorises it today (detector_quality.is_authorized)
        older_live = [r["registry_id"] for r in recon[did]
                      if r["projection_status"] == "live"
                      and (dq.is_authorized(r["registry_id"], "caption") or dq.is_authorized(r["registry_id"], "plan"))]
        older_gated = [r["registry_id"] for r in recon[did]
                       if r["projection_status"] == "live" and r["registry_id"] not in older_live]
        if older_live:
            ex.append("older path: %s authorised today (detector_quality.is_authorized) with a caller per "
                      "detector_reconciliation.csv (30 Nov)" % ", ".join(older_live))
        if older_gated:
            ex.append("PARTLY: %s had a caller on 30 Nov but the gate does not authorise it today" % ", ".join(older_gated))
        for iid in all_ideas:
            idea = ideas[iid]
            where = {"theme": "Home day-card puzzle drill (daily_plan.curriculum_theme_task)",
                     "geometry": "line lesson /training/geometry (switch BOARD_GEOMETRY_LEARNING; prod value not checked)",
                     "rules": "steps lesson", "habit": "steps lesson"}.get(idea.kind, "skill lesson (%s)" % idea.kind)
            ex.append("curriculum %s: %s, topic lesson:%s" % (iid, where, iid))
        if did in sentences:
            ex.append("PARTLY: AI coach reading pack sentence, detector_sentences.json (student sees only what the AI writes)"
                      if registered else
                      "PARTLY: a reading pack sentence exists (detector_sentences.json) but the detector is not registered, so it is never used")
        if probes.get(did):
            ex.append("PARTLY: %d probe items, probe_items.json (EXERCISE evidence, routes/diagnostic.py /probe)" % probes[did])
        if did in contract_ids:
            ex.append("PARTLY: assessment contract, data/assessment_row_contracts.py or services/micro_assessment.py")

        supply = []
        for iid in all_ideas:
            if iid in lichess_by_snake:
                c = lichess_by_snake[iid]
                supply.append("%s: %s" % (iid, " / ".join("%s %d" % (bb[2], c.get(bb[2], 0)) for bb in BANDS)))
        val = []
        for m in meas[did]:
            bit = "%s n=%d" % (m.label_set, m.n)
            if m.recall is not None:
                bit += " recall %.1f%%" % (100 * m.recall)
            if m.false_positive_rate is not None:
                bit += " FP %.1f%%" % (100 * m.false_positive_rate)
            val.append(bit)
        fp = [r["known_false_positives"] for r in recon[did] if r["known_false_positives"] not in ("", "-")]

        if f:
            fires_cell = ("%d fires, %d of %d students; costly misses %d, students with 2+ %d, "
                          "median per game %.2f; per-student MDE %s pts; above bar: %s"
                          % (f["fires"], f["students_firing"], len(fires["students"]),
                             f["costly_negative"], f["students_costly_negative_2plus"],
                             f["median_per_game"], f["mde_per_student_points"],
                             ",".join(f["students_above_bar"]) or "none"))
            e = f.get("example")
            example = ("%s %s move %s: played %s, engine %s (%s); checked: %s" % (
                e["student"], e["game"], e["move_number"], e["played"], e["best"], e["phase"],
                e.get("checked", "not checked")) if e else "")
        elif did in player:
            pr = player[did]
            ps = [u for u, v in pr["fired"].items() if isinstance(v, dict) and isinstance(v.get("p"), (int, float))]
            strong = [u for u in ps if pr["fired"][u]["p"] < P_BAR and not pr["fired"][u].get("underpowered")]
            skip = "; ".join("%s x%d" % (k, n) for k, n in list(pr["skipped"].items())[:2])
            fires_cell = ("%s detector, local run (no engine): fired for %d of 11 (%s)%s; skipped: %s; unvalidated%s"
                          % (pr["scope"], len(pr["fired_for"]), ",".join(pr["fired_for"]) or "none",
                             ("; %d of them pass p < %.1e (Bonferroni, 58 rows x 11) and are not underpowered: %s"
                              % (len(strong), P_BAR, ",".join(strong) or "none")) if ps else "",
                             skip or "none",
                             "; no production caller found for composites, and fed with any-ever move fires it fires for almost everyone"
                             if pr["scope"] == "composite" else ""))
            example = ""
        else:
            sk = fires.get("skipped", {}).get(did)
            fires_cell = ("" if not registered else
                          "registered; 0 fires on the cohort" + ("; skipped: %s" % "; ".join("%s x%d" % kv for kv in sk.items()) if sk else ""))
            example = ""
        power = ""
        if f and f["median_per_game"] > 0:
            lam = f["median_per_game"]
            # games before AND after to see the median student's costly-miss
            # rate halve (two-sided 0.05, 80% power, Poisson):
            # (1.96+0.84)^2 * (lam + lam/2) / (lam/2)^2 = 47.04 / lam
            power = ("%d games before and %d after to see a halving of %.2f costly misses per game "
                     "(two-sided 0.05, 80%% power); the cohort copy has 40 per student"
                     % (math.ceil(47.04 / lam), math.ceil(47.04 / lam), lam))

        reaches = bool(b.get("reaches_player") or older_live)
        tpl = CATEGORY.get(row["category"])
        lead = "AUTHORED (category template): " if registered else "PROPOSED: "
        if a.get("status"):
            status = a["status"]
        elif not registered and not all_ideas:
            status = "proposed"
        elif reaches and all_ideas:
            status = "exists"
        else:
            status = "partly"

        blocker = b.get("blocker") or ""
        if a.get("missing_content"):
            missing = a["missing_content"]
        elif not registered:
            missing = "PROPOSED: a detector; waiting on: " + (blocker or "no blocker recorded")
        elif reaches and all_ideas:
            missing = "NONE found by the script (it reaches a student and has a curriculum idea); not yet reviewed by hand"
        elif reaches:
            missing = "PROPOSED: a curriculum idea and practice for it"
        elif all_ideas:
            missing = "PROPOSED: a path from this detector to the student (grade %s, not authorised to speak)" % (b.get("status") or "?")
        else:
            missing = "PROPOSED: a path to the student, and a curriculum idea and practice for it"
        diag = a.get("diagnostic_method") or (
            "needs: %s" % (", ".join(b.get("needs") or []) or "board only") if registered else "PROPOSED: build the detector first")
        if fp and not a.get("diagnostic_method"):
            diag += " | known false positives: " + "; ".join(fp)

        out.append({
            "detector_id": did,
            "skill": row["category"],
            "subskill": row["detector"],
            "event_group": a.get("event_group") or "(not seen on the cohort) " + row["category"],
            "status": status,
            "possible_underlying_causes": a.get("possible_underlying_causes") or (
                lead + "investigate " + tpl[0] if tpl else "PROPOSED: not yet written"),
            "diagnostic_method": diag,
            "teaching_intervention": a.get("teaching_intervention") or (
                "teach through " + ", ".join(all_ideas) if all_ideas else
                (lead + tpl[1] if tpl else "PROPOSED: not yet written")),
            "existing_content": _cell(*ex),
            "missing_content": missing,
            "improvement_evidence": a.get("improvement_evidence") or (
                "outcomes %s; answer-memory states on %s" % ("/".join(outcomes[did]) or "-",
                                                             ", ".join("lesson:" + i for i in all_ideas))
                if all_ideas else "outcomes %s; %s" % ("/".join(outcomes[did]) or "-",
                                                     (lead + tpl[2]) if tpl else "PROPOSED: no topic yet")),
            "fires_on_cohort_schema27": fires_cell,
            "cohort_example": example,
            "prevention_power": power,
            "board_check": ("%d of %d costly-miss fires hold on the board (%.0f%%); %s"
                            % (f["board_check"]["pass"], f["board_check"]["of"],
                               100.0 * f["board_check"]["pass"] / max(1, f["board_check"]["of"]),
                               f["board_check"]["rule"]) if f and f.get("board_check") else ""),
            "registered": "yes" if registered else "no",
            "scope": b.get("scope") or "",
            "grade": b.get("status") or "",
            "bus_reaches_player": "yes" if b.get("reaches_player") else "no",
            "older_path_authorised": ";".join(older_live),
            "curriculum_ideas": ";".join(all_ideas),
            "lichess_supply": "; ".join(supply),
            "validation": "; ".join(val) or ("unvalidated" if registered else ""),
            "intended_surface": surface.get(did, ""),
            "outcomes": "/".join(outcomes[did]),
        })
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cohort", help="FOUNDATION/cohort folder (read in place)")
    ap.add_argument("--evals", help="student_evals.json with best_move_uci per move")
    ap.add_argument("--lichess", help="lichess_db_puzzle.csv.zst, to refresh the theme cache")
    ap.add_argument("--engine", help="Stockfish binary, to engine-check each cohort example")
    ap.add_argument("--example-log", help="one line per example checked")
    ap.add_argument("--pylib", help="extra folder holding zstandard, for --lichess")
    ap.add_argument("--out", default=OUT_CSV)
    args = ap.parse_args()
    if args.cohort:
        if not args.evals:
            ap.error("--cohort needs --evals")
        data = cohort_fires(args.cohort, args.evals, args.engine, args.example_log)
        with open(FIRES_CACHE, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=1, sort_keys=True)
        print("fires cache:", len(data["detectors"]), "detectors,", len(data["students"]), "students")
    if args.lichess:
        if args.pylib:
            sys.path.insert(0, args.pylib)
        lich = lichess_themes(args.lichess)
        with open(LICHESS_CACHE, "w", encoding="utf-8") as fh:
            json.dump(lich, fh, indent=1, sort_keys=True)
        print("lichess cache:", len(lich), "themes")
    rows = build(args)
    with open(args.out, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)
    print("wrote", args.out, len(rows), "rows;", Counter(r["status"] for r in rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
