"""Play simulated players through the real detector bus and report what fires.

MOHIT'S IDEA, 2026-11-30: "claude can play as a user with a coach with
Maia and the mock scenarios as players, with slow moves, faster moves,
good moves, critical moves all that stuff and see what's firing".

It solves something the behavioural detectors have never had. Lichess
themes give an independent label set for chess motifs; nothing labels
"he rushed when it mattered". A simulated player whose properties I
CONTROL is ground truth I can build: a player who always moves fast in
critical positions MUST set off the impulsiveness rows, and one who only
blunders when winning MUST set off winning-position complacency. If they
do not, the detector is wrong, not the player.

WHAT IS SIMULATED, and each is a knob rather than an accident:
  rating          Maia plays the human-like move at this strength
  blunder_when    the contexts where a deliberate error is injected
  blunder_rate    how often, inside those contexts
  seconds_fast    the clock reading for a rushed move
  seconds_slow    the clock reading for a considered one
  rush_when       the contexts where the fast clock is used

NOTHING TOUCHES PRODUCTION. Games are generated in memory and the rows
are shaped like stored analysis rows; no game, analysis or observation
is written anywhere. Prod is not read either, so this runs with no
credentials.

MAIA FOR THE MOVE, STOCKFISH FOR THE TRUTH. Maia picks what a human of
that rating would play, which makes the games realistic. Stockfish then
grades the position exactly as the real pipeline does, so cp_loss,
eval_before and best_move_uci are real numbers rather than invented
ones -- the mistake that made my hand-built fixtures useless six times
in one day.

THE REPORT IS THE POINT. Not "the detectors work" but a list: which of
the registered detectors fired, how often, on what, and WHICH NEVER
FIRED AT ALL. A detector that never fires across thousands of simulated
decisions is either very narrow or dark, and both deserve a look.
"""

import argparse
import collections
import os
import random
import sys
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import chess
import chess.engine

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.dirname(HERE)
sys.path.insert(0, BACKEND)
sys.path.insert(0, os.path.join(HERE, "difficulty"))

from services.detector_bus import (                            # noqa: E402
    MoveContext, PlayerContext, registry, run_move_detectors,
    run_player_detectors)
import services.detector_catalogue                             # noqa: E402,F401

SF_DEFAULT = (r"C:/Users/MIISCO/chess-tools/engine/stockfish"
              r"/stockfish-windows-x86-64-universal.exe")


@dataclass
class SimPlayer:
    """A player whose faults are known in advance."""
    name: str
    rating: int = 1200
    blunder_when: tuple = ()        # winning | losing | critical | always
    blunder_rate: float = 0.0
    rush_when: tuple = ()
    seconds_fast: float = 2.0
    seconds_slow: float = 25.0

    def context(self, eval_cp: Optional[float], is_critical: bool) -> set:
        ctx = set()
        if is_critical:
            ctx.add("critical")
        if eval_cp is not None:
            if eval_cp >= 200:
                ctx.add("winning")
            elif eval_cp <= -200:
                ctx.add("losing")
            else:
                ctx.add("balanced")
        ctx.add("always")
        return ctx

    def will_blunder(self, ctx: set, rng: random.Random) -> bool:
        if not (ctx & set(self.blunder_when)):
            return False
        return rng.random() < self.blunder_rate

    def seconds(self, ctx: set) -> float:
        return (self.seconds_fast if (ctx & set(self.rush_when))
                else self.seconds_slow)


PROFILES = [
    SimPlayer("steady_1200", rating=1200, blunder_when=("always",),
              blunder_rate=0.10, rush_when=(), seconds_slow=20.0),
    SimPlayer("complacent_when_winning", rating=1400,
              blunder_when=("winning",), blunder_rate=0.45,
              rush_when=("winning",), seconds_fast=2.0, seconds_slow=25.0),
    SimPlayer("rushes_the_critical", rating=1400,
              blunder_when=("critical",), blunder_rate=0.40,
              rush_when=("critical",), seconds_fast=1.5, seconds_slow=30.0),
    SimPlayer("collapses_when_losing", rating=1300,
              blunder_when=("losing",), blunder_rate=0.45,
              rush_when=("losing",), seconds_fast=2.0, seconds_slow=22.0),
    SimPlayer("solid_1800", rating=1800, blunder_when=("always",),
              blunder_rate=0.02, rush_when=(), seconds_slow=35.0),
]


def _maia():
    try:
        from maia2 import model as m2model, inference as m2inf
        mdl = m2model.from_pretrained(type="rapid", device="cpu")
        return mdl, m2inf.prepare(), m2inf
    except Exception as exc:                                   # noqa: BLE001
        print("  (Maia unavailable: %s -- falling back to engine tiers)"
              % exc)
        return None, None, None


def _maia_move(maia, board: chess.Board, rating: int) -> Optional[chess.Move]:
    mdl, prepared, inf = maia
    if mdl is None:
        return None
    try:
        probs = inf.inference_each(mdl, prepared, board.fen(), rating, rating)
        if isinstance(probs, tuple):
            probs = probs[0]
        if not isinstance(probs, dict) or not probs:
            return None
        best = max(probs.items(), key=lambda kv: kv[1])[0]
        mv = chess.Move.from_uci(str(best))
        return mv if mv in board.legal_moves else None
    except Exception:                                          # noqa: BLE001
        return None


# SCENARIO STARTS. A review that always begins from move one never
# reaches an endgame, so the endgame and mate rows cannot fire and look
# dark when they are merely unreached. The first run showed exactly that:
# 73 of 99 never fired, and most of them were endgame rows on games that
# stopped in the middlegame. These positions give every family a chance.
SCENARIOS = [
    ("opening", chess.STARTING_FEN),
    ("king and pawn", "8/8/4k3/8/8/4K3/4P3/8 w - - 0 1"),
    ("rook ending", "8/5pk1/8/8/8/8/5PK1/R6r w - - 0 1"),
    ("lucena-ish", "8/8/8/5K2/4P3/8/6k1/4R2r w - - 0 1"),
    # The obvious queen-vs-pawn FEN (black Kc3, pawn c2, white Kc1,
    # Qe1) KILLS Stockfish outright, exit code 1, on this build. It
    # is a legal position by python-chess. Replaced with a quieter
    # one, and the harness now survives an engine death either way.
    ("queen vs pawn", "8/8/8/8/2k5/8/2p5/4QK2 w - - 0 1"),
    # A bare KQ vs K position (8/8/8/4k3/8/8/4Q3/4K3) CRASHES this
    # Stockfish build outright, at MultiPV 1 as well as 4, so it is not
    # something to code around. Using a five-man mating scenario
    # instead; the engine restart below covers any other that bites.
    ("mating attack", "6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 30"),
    ("back rank", "r4rk1/5ppp/8/8/8/8/5PPP/R4RK1 w - - 0 20"),
    ("sharp middlegame",
     "r1bq1rk1/pp2bppp/2n1pn2/2pp4/3P1B2/2PBPN2/PP1N1PPP/R2Q1RK1 w - - 0 9"),
    ("minor piece ending", "8/5pk1/6p1/8/8/1B6/5PKP/8 w - - 0 1"),
    ("passed pawns", "8/1p4k1/8/1P6/6p1/8/5PK1/8 w - - 0 1"),
]


def play_game(player: SimPlayer, maia, engine, rng: random.Random,
              max_plies: int = 70,
              start_fen: str = chess.STARTING_FEN
              ) -> List[Dict[str, Any]]:
    """One game from a scenario start. Rows shaped like stored analysis."""
    try:
        board = chess.Board(start_fen)
    except (ValueError, TypeError):
        board = chess.Board()
    user_is_white = rng.random() < 0.5
    rows: List[Dict[str, Any]] = []

    while not board.is_game_over() and board.ply() < max_plies:
        is_user = (board.turn == chess.WHITE) == user_is_white
        try:
            infos = engine.analyse(board, chess.engine.Limit(depth=10),
                                   multipv=4, game=object())
        except Exception:                                      # noqa: BLE001
            break
        if isinstance(infos, dict):
            infos = [infos]
        lines = []
        for info in infos:
            sc, pv = info.get("score"), info.get("pv") or []
            if sc is None or not pv:
                continue
            lines.append((sc.relative.score(mate_score=3000) or 0, pv[0]))
        if not lines:
            break
        lines.sort(key=lambda t: -t[0])
        best_cp, best_mv = lines[0]
        is_critical = len(lines) > 1 and (best_cp - lines[1][0]) >= 100

        if not is_user:
            mv = _maia_move(maia, board, 1500) or best_mv
            board.push(mv)
            continue

        ctx = player.context(best_cp, is_critical)
        if player.will_blunder(ctx, rng) and len(lines) > 1:
            chosen_cp, mv = lines[-1]          # the worst of the top four
        else:
            mv = _maia_move(maia, board, player.rating) or best_mv
            chosen_cp = next((c for c, m in lines if m == mv), None)
            if chosen_cp is None:
                after = board.copy(stack=False)
                after.push(mv)
                try:
                    inf2 = engine.analyse(
                        after, chess.engine.Limit(depth=10), game=object())
                    chosen_cp = -(inf2["score"].relative.score(
                        mate_score=3000) or 0)
                except Exception:                              # noqa: BLE001
                    chosen_cp = best_cp

        rows.append({
            "fen_before": board.fen(),
            "move_uci": mv.uci(),
            "move": board.san(mv),
            "best_move_uci": best_mv.uci(),
            "best_move": board.san(best_mv),
            "cp_loss": max(0.0, float(best_cp - chosen_cp)),
            "eval_before": float(best_cp),
            "is_critical": is_critical,
            "time_spent_seconds": player.seconds(ctx),
            "is_opponent_move": False,
            "move_number": board.fullmove_number,
        })
        board.push(mv)
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--games", type=int, default=10,
                    help="games per simulated player; each takes the next "
                         "scenario start in turn, so 10 covers them all")
    ap.add_argument("--seed", type=int, default=20261201)
    ap.add_argument("--sf", default=os.environ.get("CHESSGURU_STOCKFISH",
                                                   SF_DEFAULT))
    args = ap.parse_args()

    rng = random.Random(args.seed)
    reg = registry()
    move_rows = [d for d, s in reg.items() if s.scope == "move"]
    player_rows = [d for d, s in reg.items() if s.scope == "player"]
    print("registered: %d move-scope, %d player-scope"
          % (len(move_rows), len(player_rows)))
    print("simulated players: %d, %d games each"
          % (len(PROFILES), args.games))
    print()

    maia = _maia()

    class Engine:
        """A Stockfish that can die and be replaced.

        One scenario killed the engine outright, every later game
        produced nothing, and the report was then destroyed by quit()
        raising in the finally block. A long review must not lose its
        results to one bad position.
        """

        def __init__(self, path):
            self.path = path
            self.deaths = 0
            self._open()

        def _open(self):
            self.eng = chess.engine.SimpleEngine.popen_uci(self.path)
            self.eng.configure({"Threads": 1, "Hash": 64})

        def analyse(self, *a, **kw):
            try:
                return self.eng.analyse(*a, **kw)
            except chess.engine.EngineTerminatedError:
                self.deaths += 1
                self._open()
                return self.eng.analyse(*a, **kw)

        def quit(self):
            try:
                self.eng.quit()
            except Exception:                                  # noqa: BLE001
                pass

    engine = Engine(args.sf)

    fired = collections.Counter()
    fired_by_player = collections.defaultdict(collections.Counter)
    player_fired = collections.defaultdict(dict)
    player_rows = collections.defaultdict(list)
    skipped = collections.Counter()
    errors = collections.Counter()
    error_text = {}
    decisions = 0
    t0 = time.perf_counter()

    try:
        for player in PROFILES:
            for g in range(args.games):
                label, fen = SCENARIOS[g % len(SCENARIOS)]
                rows = play_game(player, maia, engine, rng, start_fen=fen)
                for row in rows:
                    try:
                        board = chess.Board(row["fen_before"])
                        mv = chess.Move.from_uci(row["move_uci"])
                    except (ValueError, TypeError):
                        continue
                    if mv not in board.legal_moves:
                        continue
                    decisions += 1
                    ctx = MoveContext(board=board, move=mv, row=row)
                    out = run_move_detectors(ctx)
                    for did in out["fired"]:
                        fired[did] += 1
                        fired_by_player[player.name][did] += 1
                    for did in out["skipped"]:
                        skipped[did] += 1
                    for did, why in out["errors"].items():
                        errors[did] += 1
                        error_text.setdefault(did, why)
                    player_rows[player.name].append((row, g))
            print("  %-26s done (%d decisions so far, %.0fs)"
                  % (player.name, decisions, time.perf_counter() - t0),
                  flush=True)
    finally:
        engine.quit()
        if engine.deaths:
            print()
            print("  NOTE: the engine died and was restarted %d time(s); "
                  "those positions produced no rows." % engine.deaths)

    print()
    print("=" * 74)
    print("WHAT FIRED, over %d simulated decisions" % decisions)
    print("=" * 74)
    for did, n in fired.most_common():
        print("  %-10s %-38s %5d  (%.1f%%)"
              % (did, reg[did].name[:38], n, 100.0 * n / max(1, decisions)))

    dark = [d for d in move_rows if not fired[d]]
    print()
    print("NEVER FIRED: %d of %d move-scope detectors" % (len(dark),
                                                          len(move_rows)))
    print("-" * 74)
    print("  Narrow is not the same as dark. A row that needs a tablebase")
    print("  or an engine is SKIPPED here and listed separately below.")
    skipped_dark = [d for d in dark if skipped[d]]
    truly_dark = [d for d in dark if not skipped[d]]
    for did in truly_dark:
        print("  %-10s %s" % (did, reg[did].name[:46]))
    if skipped_dark:
        print()
        print("  skipped for a missing input (not dark): %s"
              % ", ".join(skipped_dark[:14]))

    if errors:
        print()
        print("DETECTORS THAT RAISED")
        print("-" * 74)
        for did, n in errors.most_common():
            print("  %-10s %4d  %s" % (did, n, error_text[did][:60]))

    # ---- the question the whole review exists to ask -----------------
    # Move-scope detectors describe POSITIONS. They cannot tell a player
    # who only blunders when winning from one who only collapses when
    # losing, and the first run proved it: the same five rows topped
    # every profile in the same order. Discrimination is a RATE against
    # the same player's own baseline, which is what the player-scope
    # detectors do, and the first version of this script never ran them.
    print()
    print("=" * 74)
    print("PLAYER-SCOPE: does each built-in fault actually get detected?")
    print("=" * 74)
    from services.behaviour_conditioned_rate import (
        GameFacts, MoveFacts, PlayerData)

    for player in PROFILES:
        pd = PlayerData(user_id=player.name)
        for row, gidx in player_rows[player.name]:
            gid = "%s_g%d" % (player.name, gidx)
            if gid not in pd.games:
                pd.games[gid] = GameFacts(
                    game_id=gid, time_control="blitz", user_color="white",
                    result="draw", won=False, lost=False)
            ev = row.get("eval_before")
            pd.moves.append(MoveFacts(
                game_id=gid, move_number=row.get("move_number"),
                cp_loss=float(row.get("cp_loss") or 0.0),
                eval_before=float(ev) if ev is not None else None,
                is_best=float(row.get("cp_loss") or 0.0) < 20.0,
                is_critical=bool(row.get("is_critical")),
                secs=float(row.get("time_spent_seconds") or 0.0),
                phase="middlegame"))
        out = run_player_detectors(PlayerContext(user_id=player.name,
                                                 player_data=pd))
        player_fired[player.name] = {
            k: v for k, v in out["fired"].items()
            if not v.get("_null")}
        print("  %-26s built to blunder when: %s"
              % (player.name, ",".join(player.blunder_when) or "-"))
        real = {k: v for k, v in out["fired"].items() if not v.get("_null")}
        nulls = {k: v for k, v in out["fired"].items() if v.get("_null")}
        if not real:
            print("      NOTHING FIRED (%d moves, %d evaluated, %d skipped)"
                  % (len(pd.moves), len(out["fired"]), len(out["skipped"])))
        for did, v in sorted(real.items()):
            d = v.get("delta")
            print("      FIRED %-10s %-26s delta=%s p=%s"
                  % (did, reg[did].name[:26],
                     ("%+.1fpp" % d) if isinstance(d, (int, float)) else "-",
                     ("%.3g" % v["p"]) if v.get("p") is not None else "-"))
        # the nulls that COULD have shown the built-in fault, with the
        # smallest effect each had the power to see
        powered, blind = [], []
        for did, v in nulls.items():
            mde = v.get("mde_pp")
            (blind if (mde is None or mde > 15.0) else powered).append(
                (did, mde))
        if powered:
            print("      measured nulls with power (MDE <= 15pp): %s"
                  % ", ".join("%s %.1fpp" % (d, m) for d, m in
                              sorted(powered, key=lambda t: t[1])[:4]))
        if blind:
            print("      nulls with NO power to see the fault: %d of %d"
                  % (len(blind), len(nulls)))

    print()
    print("  DISCRIMINATION CHECK: a detector that fires for every profile")
    print("  alike has not distinguished anybody.")
    everyone = set.intersection(*[set(player_fired[p.name]) for p in PROFILES])         if all(player_fired[p.name] for p in PROFILES) else set()
    only_one = {}
    for p in PROFILES:
        mine = set(player_fired[p.name])
        others = set().union(*[set(player_fired[q.name])
                               for q in PROFILES if q is not p])             if len(PROFILES) > 1 else set()
        uniq = mine - others
        if uniq:
            only_one[p.name] = sorted(uniq)
    print("  fired for EVERY profile: %s" % (sorted(everyone) or "none"))
    for name, dids in only_one.items():
        print("  fired ONLY for %-24s %s" % (name, ", ".join(dids)))

    print()
    print("BY SIMULATED PLAYER: which move-scope rows fired")
    print("=" * 74)
    for player in PROFILES:
        top = fired_by_player[player.name].most_common(5)
        print("  %-26s blunders=%s rushes=%s"
              % (player.name, ",".join(player.blunder_when) or "-",
                 ",".join(player.rush_when) or "-"))
        for did, n in top:
            print("      %-10s %-34s %4d" % (did, reg[did].name[:34], n))
    print()
    print("  %.0fs total" % (time.perf_counter() - t0))
    return 0


if __name__ == "__main__":
    sys.exit(main())
