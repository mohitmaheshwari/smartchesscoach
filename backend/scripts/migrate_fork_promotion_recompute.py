#!/usr/bin/env python3
"""
Recompute stored fork, pin and skewer motif stores from the current detectors.

WHY
---
2026-08-13: fork claims moved to the promoted view (`named_fork_evidence`).
2026-12-08 (6428664fc): a fork, pin or skewer against the player now counts
only when the engine's own line WINS something through it. Of 777 stored
skewers and 928 pins over 70 accounts, 749 and 872 won nothing. Since then new
games are counted under the new rule and ADDED to totals made under the old
one, so "you keep getting skewered" is still said on the old evidence.

Until 2026-12-09 this script left pin and skewer alone, because their
attribution was unreliable (29% and 14% of the shapes were on the board before
the move). `extract_facts` now emits only the shapes a move creates, and the
payoff proof covers all three motifs, so that reason has gone.

WHAT IT RECOMPUTES, for fork + pin + skewer (`--motifs` to narrow)
------------------------------------------------------------------
    player_profiles.motif_profile         counts + got_positions
    player_profiles.motif_recognition     offense: available / found
    player_profiles.motif_anticipation    defense: faced / allowed

Other motifs (discovered, loose) stay byte-for-byte as stored.

NOT COVERED BY THE PAYOFF RULE: only motif_profile's `got` side proves payoff.
`made_*`, recognition and anticipation are geometry in the service itself, and
this script stores what the service computes.

REFIT CANDIDATES (printed, never applied)
-----------------------------------------
  WEAKNESS_RATE   p70 of got / games           users with >=5 games
  STRENGTH_RATE   p70 of made_sound / games    users with >=5 games
  MASTERY_EDGES   p25/p50/p75/p90 of found / available, >=8 opportunities

  _DEFENSE_EDGES is deliberately not refitted: absolute percentages.

WRITING
-------
Nothing is written without --apply. --apply copies every row it will change to
a collection named player_profiles_undo_motifrefit_<time>, checks the copies,
PRINTS THAT NAME (the undo id), and only then writes. Each write goes through
only if the row is still what was read: the analysis worker writes these rows
too, and overwriting it would lose a game's tally.

USAGE
    python scripts/migrate_fork_promotion_recompute.py                  # dry run
    python scripts/migrate_fork_promotion_recompute.py --user USER_ID   # one user
    python scripts/migrate_fork_promotion_recompute.py --apply
    python scripts/migrate_fork_promotion_recompute.py --verify         # expect 0
    python scripts/migrate_fork_promotion_recompute.py --undo ID        # dry run
    python scripts/migrate_fork_promotion_recompute.py --undo ID --apply

A full run replays every analysed game. Expect an hour or more: run it
detached, outside the live backend.
"""
import argparse
import os
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pymongo import MongoClient  # noqa: E402

from services.motif_profile_service import (  # noqa: E402
    MIN_OPPS_TO_SHOW,
    MOTIFS,
    TIER_NAMES,
    _defense_tier,
    anticipation_rates,
    MASTERY_EDGES,
    STRENGTH_RATE,
    WEAKNESS_RATE,
    compute_game_anticipation,
    compute_game_motifs,
    compute_game_recognition,
    drill_row_problem,
    merge_anticipation,
    merge_motifs,
    merge_recognition,
    _tier_for,
)
from services.standard_chess import is_variant_game  # noqa: E402

UNDO_PREFIX = "player_profiles_undo_motifrefit_"
REFIT_MOTIFS = ("fork", "pin", "skewer")
STORES = ("motif_profile", "motif_recognition", "motif_anticipation")
MIN_GAMES_FOR_RATE = 5      # _verdict cutoffs
MIN_OPPS_FOR_MASTERY = 8    # mastery ladder


# ── helpers ──────────────────────────────────────────────────────────────────

def _pct(values, q):
    """Percentile with linear interpolation. statistics.quantiles needs n>=2 and
    is awkward for single explicit points, so do it directly and deterministically."""
    if not values:
        return None
    v = sorted(values)
    if len(v) == 1:
        return round(v[0], 4)
    pos = (len(v) - 1) * q
    lo, hi = int(pos), min(int(pos) + 1, len(v) - 1)
    return round(v[lo] + (v[hi] - v[lo]) * (pos - lo), 4)


def _sort_key(game_doc):
    """DETERMINISTIC chronological order. `got_positions` is truncated to the
    last 30 by merge_motifs, so which positions survive depends entirely on the
    order games are fed in. played_at_utc is the typed instant; date_played is a
    string in several shapes ("2026.05.01", "2026-05-01T..."), and either can be
    missing, so fall back through analyzed_at and finally game_id."""
    d = game_doc.get("played_at_utc") or game_doc.get("date_played")
    d = d.isoformat() if hasattr(d, "isoformat") else (str(d) if d else "")
    d = d.replace(".", "-").replace(" ", "T")
    a = game_doc.get("analyzed_at")
    a = a.isoformat() if hasattr(a, "isoformat") else (str(a) if a else "")
    return (d, a, str(game_doc.get("game_id") or ""))


def recompute_user(db, user_id):
    """Rebuild all three stores for one user from scratch. Returns
    (motif_profile, motif_recognition, motif_anticipation, n_games).

    A variant game counts for nothing, and says so. It is merged as a game with
    no moves, not passed over: the per-game stores keep every game a recompute
    did not produce, so passing it over would keep its old counts."""
    games = sorted(
        db.games.find(
            {"user_id": user_id, "is_analyzed": True},
            {"_id": 0, "game_id": 1, "date_played": 1, "played_at_utc": 1,
             "analyzed_at": 1, "user_color": 1, "pgn": 1, "opening": 1},
        ),
        key=_sort_key,
    )
    mp = None
    rec = {"by_game": {}}
    ant = {"by_game": {}}
    n = 0
    for g in games:
        a = db.game_analyses.find_one(
            {"game_id": g["game_id"]}, {"_id": 0, "stockfish_analysis.move_evaluations": 1}
        )
        mevals = ((a or {}).get("stockfish_analysis") or {}).get("move_evaluations") or []
        if not mevals:
            continue
        if is_variant_game(g):
            print(f"    left out, not standard chess: game={g['game_id']}", flush=True)
            mevals = []
        else:
            n += 1
        colour = (g.get("user_color") or "white").lower()
        # game_id IS passed — that is what lets fresh drill rows carry
        # provenance "exact" (motif_profile_service stamps it when game_id
        # is known). The old script omitted it.
        mp = merge_motifs(mp, compute_game_motifs(mevals, colour, game_id=g["game_id"]))
        rec = merge_recognition(rec, g["game_id"], g.get("date_played"),
                                compute_game_recognition(mevals))
        ant = merge_anticipation(ant, g["game_id"], g.get("date_played"),
                                 compute_game_anticipation(mevals))
    return mp, rec, ant, n


def positions(mp, motif):
    return {
        (p.get("fen"), p.get("user_blunder_move"))
        for p in (((mp or {}).get(motif) or {}).get("got_positions") or [])
        if isinstance(p, dict)
    }


def lifetime_recognition(rec, motif):
    av = fo = 0
    for g in (rec or {}).get("by_game", {}).values():
        av += (g.get("av") or {}).get(motif, 0)
        fo += (g.get("fo") or {}).get(motif, 0)
    return av, fo


def only_motifs(new_store, old_store, motifs=REFIT_MOTIFS):
    """`old_store` with ONLY these motifs replaced.

    The canonical compute_ functions run over every motif at once. The ones
    this run is not about stay byte-for-byte identical to what is stored."""
    out = dict(old_store or {})
    for m in motifs:
        if new_store and m in new_store:
            out[m] = new_store[m]
    return out


def only_motifs_by_game(new_bg, old_bg, motifs=REFIT_MOTIFS):
    """The same for the per-game stores: replace ONLY these motifs' counters
    inside each game entry. Other motifs, and games the recompute did not
    produce, are kept."""
    out = dict(old_bg or {})
    out["by_game"] = dict((old_bg or {}).get("by_game") or {})
    for gid, entry in ((new_bg or {}).get("by_game") or {}).items():
        merged = dict(out["by_game"].get(gid) or {})
        merged["date"] = entry.get("date") or merged.get("date")
        for bucket in ("av", "fo", "faced", "allowed"):
            if bucket in entry:
                cur = dict(merged.get(bucket) or {})
                for m in motifs:
                    cur[m] = (entry.get(bucket) or {}).get(m, 0)
                merged[bucket] = cur
        out["by_game"][gid] = merged
    return out


def stores_of(doc):
    """The three stores as they are on this row; an absent one stays absent."""
    return {k: doc[k] for k in STORES if k in (doc or {})}


def project(doc, computed, motifs=REFIT_MOTIFS):
    """What this ROW's stores should be. Per row, never per user: a user can
    have two rows, and one row's other motifs must not land on the other."""
    mp, rec, ant = computed
    return {
        "motif_profile": only_motifs(mp, doc.get("motif_profile"), motifs),
        "motif_recognition": only_motifs_by_game(rec, doc.get("motif_recognition"), motifs),
        "motif_anticipation": only_motifs_by_game(ant, doc.get("motif_anticipation"), motifs),
    }


# ── writing and undoing ──────────────────────────────────────────────────────

class CopyFailed(RuntimeError):
    """The rows could not be copied, so nothing was written."""


def _unchanged(_id, stores):
    """Match this row only while its three stores are still exactly `stores`."""
    return {"_id": _id, **{k: stores[k] if k in stores else {"$exists": False}
                           for k in STORES}}


def refresh(db, changes, motifs=REFIT_MOTIFS):
    """The same changes, worked out again for any row that has been written
    since it was read. A full run takes long enough for that to be common."""
    out, recomputed = [], {}
    for c in changes:
        row = db.player_profiles.find_one({"_id": c["_id"]})
        if row is None:
            continue
        before = stores_of(row)
        if before != c["before"]:
            uid = c["user_id"]
            if uid not in recomputed:
                recomputed[uid] = recompute_user(db, uid)[:3]
            c = {**c, "before": before, "after": project(row, recomputed[uid], motifs)}
        if c["before"] != c["after"]:
            out.append(c)
    return out


def apply_changes(db, changes, now=None, say=print):
    """Copy the rows, print the undo id, then write. `changes` is a list of
    {"_id", "user_id", "before", "after"}. Returns (undo_id, written, skipped)
    where skipped are the rows that changed after they were read."""
    if not changes:
        say("  nothing to write")
        return None, [], []
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y%m%d_%H%M%S")
    undo_id = UNDO_PREFIX + stamp
    copies = db[undo_id]
    if copies.count_documents({}):
        raise CopyFailed(f"{undo_id} already has rows in it; nothing was written")
    for c in changes:
        copies.insert_one({"_id": c["_id"], "user_id": c["user_id"],
                           "before": c["before"], "after": c["after"],
                           "saved_at": now or datetime.now(timezone.utc)})
    saved = copies.count_documents({})
    if saved != len(changes):
        raise CopyFailed(f"copied {saved} of {len(changes)} rows; nothing was written")
    say(f"  copied {saved} rows first")
    say(f"  UNDO ID: {undo_id}")
    written, skipped = [], []
    for c in changes:
        # BY _id: player_profiles is not unique on user_id.
        res = db.player_profiles.update_one(
            _unchanged(c["_id"], c["before"]), {"$set": c["after"]})
        (written if res.matched_count else skipped).append(c)
    return undo_id, written, skipped


def undo_changes(db, undo_id, write=False, force=False):
    """Put the copied rows back. Returns counts by outcome.

    A row the analysis worker has written since is left alone unless `force`,
    because putting the old copy back would lose the games counted since."""
    if not str(undo_id or "").startswith(UNDO_PREFIX):
        raise ValueError(f"not an undo id of this script: {undo_id!r}")
    out = Counter()
    copies = list(db[undo_id].find({}))
    if not copies:
        raise ValueError(f"no copied rows under {undo_id}")
    for c in copies:
        row = db.player_profiles.find_one({"_id": c["_id"]})
        if row is None:
            out["missing"] += 1
            continue
        now_, before, after = stores_of(row), c["before"], c["after"]
        if now_ == before:
            out["already as before"] += 1
            continue
        if now_ != after and not force:
            out["changed since"] += 1
            continue
        out["restored" if write else "would restore"] += 1
        if not write:
            continue
        change = {}
        if before:
            change["$set"] = before
        gone = {k: "" for k in STORES if k not in before}
        if gone:
            change["$unset"] = gone
        res = db.player_profiles.update_one(_unchanged(c["_id"], now_), change)
        if not res.matched_count:
            out["restored"] -= 1
            out["changed since"] += 1
    return out


def labels(mp, motif, games):
    """Reproduce _verdict's label logic EXACTLY, including the sound_rate gate.

    An earlier version omitted `sound_rate >= 0.7`, so its "strength" churn was
    not the user-visible result -- it counted users who clear the rate bar but
    fail the clean-execution bar and are therefore never shown a strength."""
    m = (mp or {}).get(motif) or {}
    g = max(games, 1)
    made_total = m.get("made_sound", 0) + m.get("made_tunnel", 0)
    sound_rate = (m.get("made_sound", 0) / made_total) if made_total else None
    got_rate = m.get("got", 0) / g
    made_rate = m.get("made_sound", 0) / g
    is_strength = (
        m.get("made_sound", 0) >= 3
        and made_rate >= STRENGTH_RATE.get(motif, 0.3)
        and (sound_rate is None or sound_rate >= 0.7)
    )
    is_weakness = m.get("got", 0) >= 3 and got_rate >= WEAKNESS_RATE.get(motif, 0.2)
    return bool(is_strength), bool(is_weakness)


def displayed_tier(rec, ant, motif, edges=None):
    """The tier the USER actually sees: the WEAKER of attack and defense, and
    only when lifetime opportunities clear MIN_OPPS_TO_SHOW.

    An earlier version reported the attack tier alone and ignored the
    visibility gate, so it both mis-stated the level and missed users crossing
    into (or out of) being shown a row at all.

    Returns None when the row is not displayed.
    """
    av, fo = lifetime_recognition(rec, motif)
    if av < MIN_OPPS_TO_SHOW:
        return None
    rate = fo / av
    off_idx = _tier_for_edges(rate, motif, edges)
    def_rate = (anticipation_rates(ant).get(motif) or {}).get("rate")
    def_idx = _defense_tier(def_rate)[0] if def_rate is not None else None
    return def_idx if (def_idx is not None and def_idx < off_idx) else off_idx


def _tier_for_edges(rate, motif, edges=None):
    """_tier_for with substitutable edges, so a CANDIDATE boundary set can be
    scored without mutating the module constant."""
    if edges is None:
        return _tier_for(rate, motif)[0]
    p25, med, p75, p90 = edges
    e = [0.0, p25, med, p75, p90, p90 + 0.15]
    for i in range(5):
        if rate < e[i + 1]:
            return i
    return 4


def legality(mp, only=None):
    """Every served drill row must have a solution legal in the position shown.

    `only` restricts to one motif, so the report never mixes the motifs this
    run rewrites with the ones it leaves alone.
    """
    ok = bad = 0
    prov = Counter()
    for motif in ([only] if only else MOTIFS):
        for p in ((mp or {}).get(motif) or {}).get("got_positions") or []:
            if not isinstance(p, dict):
                continue
            prov[p.get("provenance") or "unstamped"] += 1
            if drill_row_problem(p.get("fen_before"), p.get("solution")):
                bad += 1
            else:
                ok += 1
    return ok, bad, prov


def print_illegal_rows(mp, motif):
    """Name every row `legality` calls illegal, so it can be looked up."""
    for p in ((mp or {}).get(motif) or {}).get("got_positions") or []:
        if not isinstance(p, dict):
            continue
        problem = drill_row_problem(p.get("fen_before"), p.get("solution"))
        if problem:
            print(f"    ILLEGAL {motif}: game={p.get('game_id')} move={p.get('move_number')} "
                  f"position={p.get('fen_before')!r} answer={p.get('solution')!r} ({problem})",
                  flush=True)


# ── main ─────────────────────────────────────────────────────────────────────

def _refit_report(motif, data):
    """The candidate cutoffs for one motif. Printed for a person to decide."""
    got, made, mastery, tiers = data["got"], data["made"], data["mastery"], data["tiers"]
    qs = (.25, .50, .75, .90)
    print(f"\n--- REFIT {motif}: users with >={MIN_GAMES_FOR_RATE} games n={len(got)}, "
          f">={MIN_OPPS_FOR_MASTERY} opportunities n={len(mastery)} ---")
    print(f"  WEAKNESS_RATE current {WEAKNESS_RATE[motif]}   "
          f"old-data p70 {_pct(data['old_got'], .70)}   NEW p70 {_pct(got, .70)}")
    print(f"  STRENGTH_RATE current {STRENGTH_RATE[motif]}   "
          f"old-data p70 {_pct(data['old_made'], .70)}   NEW p70 {_pct(made, .70)}")
    print(f"  MASTERY_EDGES current {MASTERY_EDGES[motif]}")
    print(f"      old-data {[_pct(data['old_mastery'], q) for q in qs]}")
    print(f"      NEW      {[_pct(mastery, q) for q in qs]}")
    if not got or not mastery:
        print("  -> not enough users to refit this motif")
        return
    exact_w, exact_s = _pct(got, .70), _pct(made, .70)
    exact_m = [_pct(mastery, q) for q in qs]
    if not exact_w:
        # 0 is a real answer (most players were never caught this way) but not
        # a usable cutoff: every player would clear it.
        print("  -> NEW weakness p70 is 0: do not lock 0, it passes everybody")
    round_w, round_s = round(exact_w, 2), round(exact_s, 2)
    round_m = [round(x, 2) for x in exact_m]
    flips = {
        "weakness": sum((v >= exact_w) != (v >= round_w) for v in got),
        "strength": sum((v >= exact_s) != (v >= round_s) for v in made),
        "tier": sum(displayed_tier(r, a, motif, exact_m) != displayed_tier(r, a, motif, round_m)
                    for r, a in tiers),
    }
    if any(flips.values()):
        print(f"  -> rounding to two decimals changes what users see {flips}; keep the exact values")
    else:
        print(f"  -> rounding is safe: {round_w}, {round_s}, {round_m}")


def _show_undo(db, args):
    out = undo_changes(db, args.undo, write=args.apply, force=args.force)
    print(f"=== UNDO {args.undo} ===")
    for k, v in sorted(out.items()):
        if v:
            print(f"  {k}: {v}")
    if not args.apply:
        print("\nDry run -- nothing written. Add --apply to put the rows back.")
    if out["changed since"]:
        print("  Rows 'changed since' were written by something else after this run. They are\n"
              "  left alone; --force puts the old copy back and loses the games counted since.")
    return 1 if out["changed since"] or out["missing"] else 0


def main(argv=None, db=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="write (default is dry run)")
    ap.add_argument("--verify", action="store_true", help="post-apply: expect zero changes")
    ap.add_argument("--undo", metavar="ID", help="put back the rows a run copied (dry run without --apply)")
    ap.add_argument("--force", action="store_true", help="with --undo: also rows changed since")
    ap.add_argument("--motifs", default=",".join(REFIT_MOTIFS), help="default fork,pin,skewer")
    ap.add_argument("--user", help="one user_id only")
    ap.add_argument("--limit", type=int, default=0, help="cap users (debugging only)")
    args = ap.parse_args(argv)
    motifs = tuple(m.strip() for m in args.motifs.split(",") if m.strip())
    if not motifs or any(m not in REFIT_MOTIFS for m in motifs):
        ap.error(f"--motifs takes any of {','.join(REFIT_MOTIFS)}")
    if args.verify and (args.apply or args.undo):
        ap.error("--verify only reads; use it on its own")
    if args.force and not args.undo:
        ap.error("--force goes with --undo")

    if db is None:
        db = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))[
            os.environ.get("DB_NAME", "chess_coach")
        ]
    if args.undo:
        return _show_undo(db, args)

    rows = list(db.player_profiles.find(
        {"user_id": args.user} if args.user else {},
        {"_id": 1, "user_id": 1, **{k: 1 for k in STORES}}))
    by_user = defaultdict(list)
    for r in rows:
        if r.get("user_id"):
            by_user[r["user_id"]].append(r)
    users = list(by_user.items())
    if args.limit:
        users = users[: args.limit]

    print(f"=== {'VERIFY' if args.verify else ('APPLY' if args.apply else 'DRY RUN')} "
          f"({', '.join(motifs)}) ===")
    print(f"documents: {sum(len(d) for _, d in users)}   unique users: {len(users)}   "
          f"duplicated: {sum(len(d) > 1 for _, d in users)}\n")

    data = {m: defaultdict(list) for m in motifs}
    counts, tallies = Counter(), Counter()
    label_moves, tier_moves = Counter(), Counter()
    prov_total = Counter()
    store_changed = Counter()
    changes = []

    # ETA is GAMES-weighted: users differ by ~700x.
    game_query = {"is_analyzed": True}
    if args.user or args.limit:
        game_query["user_id"] = {"$in": [u for u, _ in users]}
    total_games = db.games.count_documents(game_query)
    t_start = datetime.now(timezone.utc)
    games_done = 0
    for i, (uid, docs) in enumerate(users, 1):
        *computed, n = recompute_user(db, uid)
        games_done += n
        elapsed = (datetime.now(timezone.utc) - t_start).total_seconds()
        rate = games_done / elapsed if elapsed else 0
        eta = (total_games - games_done) / rate if rate else 0
        print(f"  [{i}/{len(users)}] {uid[:18]} games={n:5} "
              f"({games_done}/{total_games}) elapsed={elapsed/60:.1f}m "
              f"eta={eta/60:.1f}m @{rate*60:.0f} games/min", flush=True)
        if n == 0:
            continue

        for d in docs:
            before, after = stores_of(d), project(d, computed, motifs)
            # ALL THREE stores: keying on the profile alone once left the other
            # two stale while --verify reported nothing to do.
            if before != after:
                changes.append({"_id": d["_id"], "user_id": uid, "before": before, "after": after})
                for k in STORES:
                    store_changed[k] += int(before.get(k) != after[k])

        # Analytics count each USER once, whatever rows they have.
        old = docs[0]
        new = project(old, computed, motifs)
        mp, rec, ant = (new[k] for k in STORES)
        old_mp = old.get("motif_profile")
        for m in motifs:
            f, of = mp.get(m) or {}, (old_mp or {}).get(m) or {}
            for k in ("made_sound", "made_tunnel", "got"):
                counts[m, k, "old"] += of.get(k, 0)
                counts[m, k, "new"] += f.get(k, 0)
            o, nw = positions(old_mp, m), positions(mp, m)
            tallies[m, "added"] += len(nw - o)
            tallies[m, "dropped"] += len(o - nw)
            if n >= MIN_GAMES_FOR_RATE:
                data[m]["got"].append(f.get("got", 0) / n)
                data[m]["made"].append(f.get("made_sound", 0) / n)
                data[m]["old_got"].append(of.get("got", 0) / n)
                data[m]["old_made"].append(of.get("made_sound", 0) / n)
            for key, store in (("mastery", rec), ("old_mastery", old.get("motif_recognition"))):
                av, fo = lifetime_recognition(store, m)
                if av >= MIN_OPPS_FOR_MASTERY:
                    data[m][key].append(fo / av)
            data[m]["tiers"].append((rec, ant))
            old_t = displayed_tier(old.get("motif_recognition"), old.get("motif_anticipation"), m)
            new_t = displayed_tier(rec, ant, m)
            if old_t != new_t:
                name = ["(not shown)" if t is None else TIER_NAMES[t] for t in (old_t, new_t)]
                tier_moves[f"{m}: {name[0]} -> {name[1]}"] += 1
            for what, was, is_ in zip(("strength", "weakness"), labels(old_mp, m, n), labels(mp, m, n)):
                if was != is_:
                    label_moves[f"{m}: {what} {was} -> {is_}"] += 1
            ok, bad, prov = legality(mp, only=m)
            tallies[m, "legal"] += ok
            tallies[m, "illegal"] += bad
            print_illegal_rows(mp, m)
            prov_total += prov

    # ── report ──
    for m in motifs:
        print(f"\n--- {m} ---")
        for k in ("made_sound", "made_tunnel", "got"):
            o, nw = counts[m, k, "old"], counts[m, k, "new"]
            print(f"  {k:12} {o:6} -> {nw:6}  ({nw - o:+d}"
                  + (f", {100*(nw-o)/o:+.0f}%)" if o else ")"))
        print(f"  drill positions: +{tallies[m, 'added']} -{tallies[m, 'dropped']}   "
              f"legal {tallies[m, 'legal']}, illegal {tallies[m, 'illegal']} (MUST be 0)")
    print(f"\n  provenance: {dict(prov_total)}")
    print(f"  rows needing a write: {len(changes)}   by store: {dict(store_changed)}")
    for m in motifs:
        _refit_report(m, data[m])
    print("\n--- what users would see change, under the CURRENT cutoffs ---")
    print(f"  weakness+strength labels: {dict(label_moves) or 'none'}")
    print(f"  mastery tiers: {dict(tier_moves) or 'none'}")

    if args.verify:
        print(f"\n  VERIFY: {len(changes)} rows still differ (expected 0 after an apply)")
        return 1 if changes else 0
    if any(tallies[m, "illegal"] for m in motifs):
        print("\n  STOP: a recomputed drill answer is illegal in its own position. Nothing written.")
        return 1
    if not args.apply:
        print("\nDry run -- nothing written. Re-run with --apply to write.")
        return 0

    print()
    changes = refresh(db, changes, motifs)
    if any(legality(c["after"]["motif_profile"], only=m)[1] for c in changes for m in motifs):
        for c in changes:
            for m in motifs:
                print_illegal_rows(c["after"]["motif_profile"], m)
        print("  STOP: a recomputed drill answer is illegal in its own position. Nothing written.")
        return 1
    _undo_id, written, skipped = apply_changes(db, changes)
    print(f"  wrote {len(written)} of {len(changes)} rows")
    if skipped:
        print(f"  SKIPPED {len(skipped)}: they changed while this ran (a game was analysed).")
        print("  Run again with --apply --user for each:")
        for c in skipped:
            print(f"    {c['user_id']}")
        return 1
    print("  now run --verify: it must report 0.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
