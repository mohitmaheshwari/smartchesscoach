"""Generate the outside-help brief for the waived detector rows.

DERIVED, NOT TYPED. Every row's spec text is the catalogue's own
fire_or_qualifying_observation and must_not_fire columns; every blocker
is the reason already in data/detector_waivers.json. Nothing here
paraphrases a row, because a paraphrase is where a canonical concept
quietly changes meaning.
"""
import csv
import io
import json
import os
import re

BACKEND = r"c:/Users/MIISCO/smartchesscoach/backend"
OUT = r"c:/Users/MIISCO/smartchesscoach/docs/detector_programme"

cat = {}
with io.open(os.path.join(BACKEND, "data", "detector_catalogue_v1.csv"),
             encoding="utf-8") as fh:
    for r in csv.DictReader(fh):
        did = r[list(r.keys())[0]].strip()
        cat[did] = r

w = json.load(io.open(os.path.join(BACKEND, "data", "detector_waivers.json"),
                      encoding="utf-8"))
waivers = w["waivers"] if "waivers" in w else list(w.values())[0]

fns = {}
for mod in ("shape_detectors", "tactic_event_facts", "board_facts",
            "position_facts", "pawn_structure_facts", "board_geometry_service",
            "line_motif_geometry", "geometry_plans", "caption_facts_verified"):
    p = os.path.join(BACKEND, "services", "%s.py" % mod)
    if not os.path.exists(p):
        continue
    s = io.open(p, encoding="utf-8").read()
    fns.setdefault(mod, []).extend(
        sorted(m.group(1) for m in re.finditer(r"^def ([a-z]\w+)", s, re.M)))

TOTAL_FNS = sum(len(set(v)) for v in fns.values())


def rows_for(bucket):
    out = [x for x in waivers if x["bucket"] == bucket]
    out.sort(key=lambda x: x["id"])
    return out


def spec_block(x):
    c = cat.get(x["id"], {})
    fire = (c.get("fire_or_qualifying_observation") or "").strip()
    never = (c.get("must_not_fire") or "").strip()
    L = ["### %s - %s" % (x["id"], x["name"]), ""]
    L.append("**Fires when:** %s" % (fire or "_the catalogue says nothing_"))
    L.append("")
    L.append("**Must not fire on:** %s" % (never or "_nothing recorded_"))
    L.append("")
    if not x.get("reason_source", "").startswith("generated"):
        L.append("**Blocked on:** %s" % x["reason"])
        L.append("")
    return "\n".join(L)


HEADER = """# Waived detector rows: what is needed to build them

**Who this is written for:** a chess-literate engineer or model with **no
access to this codebase, its database, or its engine**. Everything needed
to answer is in this document.

**What this is.** ChessGuru keeps a canonical catalogue of **523
detectors** - the full list of things a coach can notice about how
someone plays. **215 are built and registered. 308 are waived**, meaning
the row is recorded, it is not deleted, and nothing currently answers it.

This document asks for help with **%(actionable)d of those 308**. The
other %(blocked)d are blocked on data, infrastructure or product surfaces
that no amount of algorithm design can supply; they are listed in Part 4
so it is clear they were not forgotten.

---

## Part 0 - The ask, precisely

Two different kinds of help, and they must not be mixed.

**Group A, %(board)d rows: write the algorithm.** These are provable from
a chess position plus the move played. No judgement call is open - the
catalogue already says what fires and what must not. What is missing is
the code. For each row: the decision procedure in plain steps, the exact
condition that makes it fire, and the condition that keeps it silent.

**Group B, %(definition)d rows: write the operational definition.** These
describe something real about a player - judgement, calculation,
planning, self-awareness - but no observable has been named yet. "He
changes plan too often" is a true description and not a measurement. For
each row: what observable sequence of moves or evaluations counts as
this, what denominator it should be a rate over, and what would make the
reading wrong.

**For both groups the answer must be falsifiable.** A plausible
definition that cannot be checked is worse than none, because it ships
and nobody notices. This programme has already measured four different
readings of "trapped piece" against independent labels; three were
plausible and failed their controls. So every answer ends with: *how
would you tell if this is wrong?*

---

## Part 1 - What you are writing against

### The interface

A detector is one function. It receives a context and returns either
`None` (did not fire) or a dict describing what it saw.

```python
@dataclass
class MoveContext:
    board:       chess.Board   # python-chess, the position BEFORE the move
    move:        chess.Move    # the move actually played
    row:         dict          # the stored analysis row
    user_rating: int | None
    phase:       str           # "opening" | "middlegame" | "endgame"
    engine:      object | None # an open Stockfish, or None
    tb:          object | None # an open Syzygy tablebase, or None
    prev_move:   chess.Move | None   # the opponent's immediately prior move

    # computed on first use and shared between detectors:
    cp_loss      -> float          # what the played move lost, in centipawns
    eval_before  -> float | None   # evaluation before the move, PLAYER-relative
    legal_moves  -> list[chess.Move]
    after_board  -> chess.Board    # the position the played move produced
    stored_line  -> list[str]      # the engine's best line, already computed
    multipv      -> list[float]    # scores of the top engine moves, best first
    tablebase    -> dict | None    # exact result, five men or fewer
```

A detector declares what it needs (`needs={"after_board", "multipv"}`)
and is skipped with a recorded reason when that is unavailable - so
asking for the engine is allowed, but it costs coverage.

Three scopes exist. **move** runs on one decision. **player** runs over
everything one person has played. **composite** reads which other
detectors fired. (A `game` scope exists in the type and has no runner -
do not propose one.)

### Two things that have caused real bugs here

1. **Evaluations carry two different sign conventions.** The stored
   analysis rows are WHITE-relative. The player-level objects are
   PLAYER-relative. Crossing them double-flips every black game. State
   which one a definition assumes.
2. **Opponent moves have no engine truth.** Only the player's own
   decisions were analysed. A definition that needs to know how good the
   opponent's move was cannot be computed, and should say so rather than
   assume it.

### What already exists - do not write these again

%(fncount)d geometry and fact functions are already in the repo. If a row
is served by one of them, say so instead of writing a new algorithm:
three rows turned out this week to be pointed at the weaker of two
existing implementations, and re-pointing is far cheaper than new code.

%(fnlist)s

### The bar an answer has to clear

A detector may run in shadow as soon as it is written. It may **speak to
a user** only once it is measured against an **independent label set** -
4.4 million Lichess puzzles carrying human-assigned theme labels - with:

- **recall >= 0.95** on **n >= 200** labelled positions, and
- **a measured false-positive rate** on a negative control: positions
  that look similar and are NOT labelled with this theme.

The control is the part that is not optional. 400 out of 400 on the
positive set means nothing on its own. If a row maps to a Lichess theme
name, say which. If nothing outside labels it, say that too - the row
then needs a different kind of evidence, and that needs to be known up
front rather than discovered after it is built.

Also: **a null result needs its power.** "It never fired" is not a
finding unless the smallest effect the test could have detected is
stated beside it.

---
"""

parts = []
board = rows_for("board")
definition = rows_for("definition")
other = ["prerequisite", "tablebase", "product", "unproven", "data"]

fnlist = "\n".join(
    "- `services/%s.py` - %s" % (m, ", ".join("`%s`" % f for f in sorted(set(v))))
    for m, v in sorted(fns.items()))

parts.append(HEADER % dict(
    actionable=len(board) + len(definition),
    blocked=len(waivers) - len(board) - len(definition),
    board=len(board), definition=len(definition),
    fncount=TOTAL_FNS, fnlist=fnlist))

parts.append("""
## Part 2 - Group A: %d rows that need an algorithm

Each of these is decidable from the board and the move. The catalogue's
own wording is reproduced verbatim below; it is the specification, not a
summary of one.
""" % len(board))

cur = None
for x in board:
    if x["category"] != cur:
        cur = x["category"]
        parts.append("\n## A - %s\n" % cur)
    parts.append(spec_block(x))

parts.append("""
## Part 3 - Group B: %d rows that need an operational definition

These are not missing code. They are missing a decision about what in
the record counts as the thing. The useful answer names an observable, a
denominator, and a way to be wrong.

Where a blocker is recorded below, it is the specific primitive that is
missing - those rows need either a definition that avoids it, or an
argument for why it has to be built.
""" % len(definition))

cur = None
for x in definition:
    if x["category"] != cur:
        cur = x["category"]
        parts.append("\n## B - %s\n" % cur)
    parts.append(spec_block(x))

parts.append("\n## Part 4 - The %d rows this document does NOT ask about\n"
             % sum(len(rows_for(b)) for b in other))
parts.append("Listed so it is visible that they are tracked, not dropped. "
             "No algorithm unblocks them.\n")

WHY = {
    "prerequisite": "**Blocked on a missing primitive.** Something the "
    "detector needs is stored nowhere: the clock reading at a move, a "
    "rating series over time, whether a move was active or passive. These "
    "need a backfill or a capture change - a product decision, not an "
    "algorithm. The specific primitive is named per row.",
    "tablebase": "**Blocked on the tablebase oracle.** These need exact "
    "endgame results. The Syzygy files are not on the server "
    "(`/opt/chessguru/human_chess` is empty), so the probe returns "
    "nothing. This is an ops task.",
    "product": "**Blocked on a product surface that does not exist.** "
    "Training effectiveness cannot be measured until training itself is "
    "logged: which drill was served, what was answered, whether it was "
    "retried. Nothing records that yet.",
    "unproven": "**Code exists and has never been validated.** These need "
    "a measurement, not an algorithm - that work is mine.",
    "data": "**Blocked on a data gap specific to the row.**",
}
for b in other:
    sel = rows_for(b)
    if not sel:
        continue
    parts.append("\n### %s (%d rows)\n\n%s\n" % (b, len(sel), WHY.get(b, "")))
    for x in sel:
        r = x["reason"]
        if x.get("reason_source", "").startswith("generated"):
            r = "_no specific blocker is recorded yet_"
        parts.append("- **%s %s** - %s" % (x["id"], x["name"], r))
    parts.append("")

parts.append("""
---

## Part 5 - What to send back

Per row, this shape. Short is fine; a precise two-sentence answer beats a
page of prose.

```
CG-xx-yy
  fires when:       <the condition, in terms of the interface in Part 1>
  stays silent on:  <the must-not-fire condition, made concrete>
  needs:            <board only | after_board | multipv | prev_move |
                     tablebase | something not available>
  lichess theme:    <the theme name that would label this, or "none">
  negative control: <which look-alike positions must NOT fire>
  how you'd know it's wrong: <the measurement that would refute it>
```

If a row cannot be answered - the catalogue wording is ambiguous, or the
thing genuinely is not decidable from what Part 1 offers - say that
instead of producing something plausible. A row returned as "not
decidable, because X" is a useful answer and will be recorded as that
row's blocker. A confident algorithm for an undecidable row costs more
than silence, because it will be built and measured before anyone finds
out.
""")

os.makedirs(OUT, exist_ok=True)


def write(name, chunks):
    p = os.path.join(OUT, name)
    io.open(p, "w", encoding="utf-8", newline="\n").write("\n".join(chunks))
    print("  %-44s %6.1f KB" % (name, os.path.getsize(p) / 1024.0))


# the whole thing, for the record
write("waived_rows_outside_brief.md", parts)

# and two self-contained halves, because 182 rows in one paste gets 182
# shallow answers. Each carries Parts 0, 1 and 5 so it stands alone.
context = parts[0]
tail = parts[-1]


def half(group, rows, lead):
    out = [context, lead]
    cur = None
    for x in rows:
        if x["category"] != cur:
            cur = x["category"]
            out.append("\n## %s - %s\n" % (group, cur))
        out.append(spec_block(x))
    out.append(tail)
    return out


write("waived_rows_group_a_algorithms.md",
      half("A", board, parts[1] + "\n> **This file is Group A only.** Group B "
           "(the %d rows needing an operational definition) is in a separate "
           "file. Answer these in category batches rather than all %d at "
           "once.\n" % (len(definition), len(board))))
write("waived_rows_group_b_definitions.md",
      half("B", definition, parts[len(board) * 1 + 2] if False else
           ("""
## Part 3 - Group B: %d rows that need an operational definition

> **This file is Group B only.** Group A (the %d rows needing an
> algorithm) is in a separate file.

These are not missing code. They are missing a decision about what in
the record counts as the thing. The useful answer names an observable, a
denominator, and a way to be wrong.

Where a blocker is recorded below, it is the specific primitive that is
missing - those rows need either a definition that avoids it, or an
argument for why it has to be built.
""" % (len(definition), len(board)))))

print("group A %d, group B %d, not asked %d"
      % (len(board), len(definition), sum(len(rows_for(b)) for b in other)))
