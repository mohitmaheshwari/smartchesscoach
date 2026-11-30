"""Prove the shape detectors without a human and without an engine.

MOHIT, 2026-11-30: "claude chess intelligence is much more than a human
coach, so why can't we use that? if you run it, why can't you prove it?"

He is right, and "PARTIAL / never validated" was being read as though it
meant "waiting for somebody's blessing". For these detectors it means
nobody ran them. A fork is not a matter of opinion: a piece either attacks
two men that cannot both be saved, or it does not. That is settled on the
board.

HOW THIS AVOIDS MARKING MY OWN HOMEWORK. Three separate things, because
one would not be enough:

1. An INDEPENDENT VERIFIER, written here from the definition of the motif
   rather than from shape_detectors.py. It does not import the detector,
   does not share a helper with it, and reaches its verdict by exhaustive
   search: after the candidate move, does the mover attack two or more
   enemy men it can actually win, and is there NO legal reply that saves
   them both? Every reply is tried. There is no threshold to tune and
   nothing to believe.

2. An INDEPENDENT LABEL SET for recall. The Lichess puzzle corpus carries
   a `fork` theme written by people who have never seen our code, on
   4.4M positions. Precision I can settle alone; recall I cannot, because
   it asks what the detector did NOT say, and for that I need positions
   somebody else already called forks.

3. DISAGREEMENTS ARE PRINTED AS POSITIONS, not as a score. Where the
   detector and the verifier differ, the FEN and the move go in the
   report so the case can be read and judged on its merits. A number that
   cannot be opened is not evidence.

WHAT THIS CANNOT SETTLE, stated so it is not glossed. Whether the motif is
the right thing to TEACH a 900-rated player is a product question, and no
amount of board truth answers it.
"""

import argparse
import ast
import collections
import os
import sys

import chess

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from services.shape_detectors import detect_all_shapes   # noqa: E402

VALUE = {chess.PAWN: 100, chess.KNIGHT: 300, chess.BISHOP: 320,
         chess.ROOK: 500, chess.QUEEN: 900, chess.KING: 100000}

FORK_SHAPES = {"knight_fork", "bishop_fork", "rook_fork", "queen_fork",
               "pawn_fork", "fork"}


# ---------------------------------------------------------------- verifier

def _winnable_targets(board, attacker_sq, mover_colour):
    """Enemy men this attacker hits that are worth taking.

    Worth taking means: undefended, or worth more than the attacker. A
    defended pawn attacked by a queen is not a target in any useful sense.
    """
    piece = board.piece_at(attacker_sq)
    if piece is None:
        return []
    out = []
    for sq in board.attacks(attacker_sq):
        victim = board.piece_at(sq)
        if victim is None or victim.color == mover_colour:
            continue
        if victim.piece_type == chess.KING:
            out.append(sq)                      # check counts as a target
            continue
        defended = board.is_attacked_by(not mover_colour, sq)
        if (not defended) or VALUE[victim.piece_type] > VALUE[
                piece.piece_type]:
            out.append(sq)
    return out


def verify_fork(board, move):
    """Is `move` a fork? Decided by exhaustive reply search, nothing else.

    Written from the definition. It does not consult shape_detectors.
    """
    mover = board.turn
    after = board.copy(stack=False)
    after.push(move)
    targets = _winnable_targets(after, move.to_square, mover)
    if len(targets) < 2:
        return False, "attacks %d winnable men, needs 2" % len(targets)

    # Can the defender save EVERYTHING with one reply? A fork does not
    # require two targets to SURVIVE -- it requires that both cannot be
    # saved, so one surviving winnable target is the whole point.
    #
    # My first version demanded two survivors and scored 7.0% against the
    # shipped detector's 50.5% on labelled forks. The verifier was wrong,
    # not the detector: after Ne2+ the king steps aside and the queen is
    # still hanging, which is precisely a fork. Writing the independent
    # check does not exempt it from being checked.
    for reply in after.legal_moves:
        nxt = after.copy(stack=False)
        nxt.push(reply)
        if nxt.is_checkmate():
            return False, "defender mates in one, so nothing is won"
        here = nxt.piece_at(move.to_square)
        if here is None or here.color != mover:
            # The forking piece was taken. That only saves the defender if
            # taking it was not itself a losing trade.
            if not nxt.is_attacked_by(mover, move.to_square):
                return False, ("forking piece captured by %s and not "
                               "defended" % reply.uci())
            continue
        if not _winnable_targets(nxt, move.to_square, mover):
            return False, "reply %s saves everything" % reply.uci()
    return True, "attacks %d winnable men, no reply saves them all" % (
        len(targets),)


# ------------------------------------------------------------------ corpus

def puzzle_positions(db, limit, theme=None):
    """Solver-side positions from the Lichess corpus.

    moves[0] is the opponent's move; moves[1] is the solver's, verified
    500/0 on mateIn1 in earlier work. We hand the detector the position the
    solver faced and the move the solver played.
    """
    q = {}
    if theme:
        q["themes"] = theme
    proj = {"_id": 0, "puzzle_id": 1, "fen": 1, "moves": 1, "themes": 1,
            "rating": 1}
    for doc in db.lichess_puzzles.find(q, proj).limit(limit):
        mv = doc.get("moves")
        if isinstance(mv, str):
            try:
                mv = ast.literal_eval(mv)
            except (ValueError, SyntaxError):
                continue
        if not mv or len(mv) < 2:
            continue
        try:
            board = chess.Board(str(doc["fen"]))
            board.push(chess.Move.from_uci(str(mv[0])))
            solver = chess.Move.from_uci(str(mv[1]))
            if solver not in board.legal_moves:
                continue
        except (ValueError, TypeError, AssertionError, KeyError):
            continue
        themes = doc.get("themes")
        if isinstance(themes, str):
            try:
                themes = ast.literal_eval(themes)
            except (ValueError, SyntaxError):
                themes = []
        yield doc.get("puzzle_id"), board, solver, list(themes or [])


def detector_fork_names(board, move):
    """What the SHIPPED detector says, through its real runner."""
    try:
        shapes = detect_all_shapes(board) or []
    except Exception:                                          # noqa: BLE001
        return set(), True
    # The real keys are `pattern_id` and `executing_move`. I first guessed
    # shape/name/type and move/move_uci/uci, and the harness reported the
    # detector firing on 0.0% of 400 labelled fork puzzles. That zero was
    # my field names, not the detector -- which is why a zero gets a
    # positive control before it gets written down.
    # STRICT vs LOOSE, because the difference is the measurement.
    # The detectors emit two kinds of fire: one names the executing move,
    # and one (a knight ALREADY forking from where it stands) carries
    # executing_move=None. Treating a null as a match counts a fork that
    # was on the board before the solver moved as the detector having
    # found the solver's move. That inflates recall, so both are returned
    # and the strict figure is the one quoted.
    strict, loose = set(), set()
    for sh in shapes:
        nm = str(sh.get("pattern_id") or "")
        if nm not in FORK_SHAPES and "fork" not in nm:
            continue
        mv = sh.get("executing_move")
        if mv and str(mv) != "None":
            if str(mv) == move.uci():
                strict.add(nm)
                loose.add(nm)
        else:
            loose.add(nm)
    return (strict, loose), False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=3000)
    ap.add_argument("--theme", default="fork")
    ap.add_argument("--show", type=int, default=6)
    ap.add_argument("--not-theme", default="",
                    help="skip puzzles carrying this theme, which with an "
                         "empty --theme gives the precision half")
    args = ap.parse_args()

    uri = os.environ.get("CHESSGURU_RO_URI")
    if not uri:
        sys.exit("set CHESSGURU_RO_URI")
    from pymongo import MongoClient
    db = MongoClient(uri, serverSelectionTimeoutMS=25000)["chess_coach"]

    tally = collections.Counter()
    disagree = {"det_only": [], "ver_only": []}
    for pid, board, move, themes in puzzle_positions(db, args.limit,
                                                     args.theme or None):
        if args.not_theme and args.not_theme in themes:
            continue
        pair, err = detector_fork_names(board, move)
        if err:
            tally["detector raised"] += 1
            continue
        det, loose = pair
        if loose and not det:
            tally["loose only (pre-existing fork)"] += 1
        ok, why = verify_fork(board, move)
        tally["positions"] += 1
        if det and ok:
            tally["both say fork"] += 1
        elif det and not ok:
            tally["detector only"] += 1
            if len(disagree["det_only"]) < args.show:
                disagree["det_only"].append(
                    (pid, board.fen(), move.uci(), sorted(det), why))
        elif ok and not det:
            tally["verifier only"] += 1
            if len(disagree["ver_only"]) < args.show:
                disagree["ver_only"].append(
                    (pid, board.fen(), move.uci(), [], why))
        else:
            tally["neither"] += 1

    n = tally["positions"]
    print("LICHESS '%s' PUZZLES, solver's move  (n=%d)" % (args.theme, n))
    print("=" * 74)
    for k in ("both say fork", "detector only", "verifier only", "neither",
              "detector raised"):
        if tally[k]:
            print("  %-22s %6d  %5.1f%%" % (k, tally[k],
                                            100.0 * tally[k] / max(1, n)))
    print()
    agree = tally["both say fork"] + tally["neither"]
    print("  detector and independent verifier agree on %.1f%% of positions"
          % (100.0 * agree / max(1, n)))
    print()
    print("  Against the Lichess label, on puzzles IT calls a fork:")
    print("    shipped detector finds   %5.1f%%"
          % (100.0 * (tally["both say fork"] + tally["detector only"])
             / max(1, n)))
    print("    independent verifier     %5.1f%%"
          % (100.0 * (tally["both say fork"] + tally["verifier only"])
             / max(1, n)))
    print()
    print("  Neither number is precision -- these are all labelled forks,")
    print("  so this is RECALL. Precision needs non-fork positions too.")

    for key, title in (("det_only", "DETECTOR SAYS FORK, VERIFIER DOES NOT"),
                       ("ver_only", "VERIFIER SAYS FORK, DETECTOR DOES NOT")):
        if not disagree[key]:
            continue
        print()
        print(title)
        print("-" * 74)
        for pid, fen, uci, det, why in disagree[key]:
            print("  puzzle %s  move %s  %s" % (pid, uci,
                                                ",".join(det) or ""))
            print("    %s" % fen)
            print("    verifier: %s" % why)


if __name__ == "__main__":
    main()
