# Teaching the real idea in the find-a-motif drill

Scope document. Nothing is built from this until Mohit signs it off.

Fixes 1 and 2 below (answer set, serve gate) were signed off on 2026-12-01 and
are being built. **This document is fix 3 only**, and fix 3 is the one that
needs a decision, because it is a new capability rather than a repair.

---

## The fault, on one real position

Mohit, on `/training/find/skewer`, 2026-12-01: *"it should teach the lesson
there, it is a skewer pattern so whats the idea behind Be3 and any other
move"*.

The position, from his own `game_f2c022e03856`, move 7:

```
r2qkbnr/ppp2pp1/3p3p/4p3/2BnP1b1/P1NP1N2/1PP2PPP/R1BQK2R w KQkq - 1 7
```

The page told him: *"Two of their pieces are on one line, and the bigger one
is in front. Find the move that attacks the line."* and, after he got it
wrong: *"When two of their pieces sit on one line, the back one cannot be
defended by moving the front one."*

Measured on this board, both sentences are wrong about it:

- The alignment the tagger found is **knight on d4 in front, pawn on a7
  behind**. White has **zero** attackers on a7 and the a8 rook defends it.
  There is nothing behind the line to win, so the second sentence is false
  here: the back one is defended, and not by moving the front one.
- The a7 pawn appears in **none** of the engine lines for this position.

What Be3 actually does, measured:

```
d4 knight   before Be3:  white attackers [f3]      black defenders [e5]
            after  Be3:  white attackers [e3, f3]  black defenders [e5]

after 7.Be3 c6 8.Bxd4 exd4 9.Ne2   d4 holds a black PAWN
                                   white attackers [e2, f3]
                                   black defenders []
```

The idea is: **a knight has camped on d4 where no pawn can chase it; add a
second attacker, trade it off, and the pawn that recaptures is left weak and
attackable.** That is a plan, not a tactic — Stockfish plays `Be3` and `Bxd4`
in its top three lines whatever Black does.

The page cannot say any of that, because it does not compute it. It prints one
authored sentence per motif from `services/lesson_question_spec.py` and the
same `teaching` string for every position in `motif_drill_service.grade()`.

## Why this is not a wording fix

Rewording the canned sentence makes it vaguer, not truer. The sentence has to
be about *this board* or it will be false on some board, and we have already
measured how often: of 4,546 skewer-tagged positions, **82.3% have nothing to
win behind the line**, so the stock skewer sentence is false about most of the
pool it is printed on.

## What to build

A per-position lesson, computed from the board, worded by the model, never the
other way round. This follows the standing rule `LLM writes English, never
chess` and the detector-gate discipline: a sentence may only be printed when a
deterministic check has proved it true of this position.

**The facts, all of them already computable with python-chess and the engine
PV we will now be storing for fixes 1 and 2:**

| fact | how |
|---|---|
| what the move attacks | attackers/defenders of each enemy piece, before and after |
| whether that changes the count | the same two sets, differenced |
| whether material is winnable | static exchange on the target square |
| what recaptures, and with what | the engine PV, already stored |
| what the target becomes | piece type on the square after the PV |
| whether the new target is weak | attackers/defenders of it, after the PV |
| whether the move is urgent or a standing plan | is the same move still best after the opponent's best reply |

That last row is what separates a tactic from a plan, and it is the distinction
the current card gets wrong on every position like this one.

**Where it goes.** Through `services/caption_pipeline.py`, the central layer.
Not bespoke prose in the drill service — the repo ships a `caption-guard`
pre-commit hook that refuses new caption prose outside that layer, and it is
right to.

**What it must never do.** Print a sentence no check has proved. A lesson we
cannot prove for a position is a reason not to serve that position, not a
reason to fall back to the stock sentence. That is the same rule as
`feedback_fix_it_never_silence_it` read the other way round: the fallback IS
the silence here, because it looks like teaching and is not.

## How we will know it worked

Not "the sentences read well". On a held-out set of drill positions, every
printed clause is re-checked against the board facts it claims, and the bar is
**zero false statements**, not a rate. The stock sentence currently fails that
bar on an estimated 82.3% of skewer positions, which is the number to beat and
it is not a hard one.

Second bar, and the harder one: on the positions where we can prove a lesson,
a reader who is 1200 should be able to say what to look for next time. That is
a judgement call and it needs Mohit or a coach to read a sample, not a metric.

## What this costs

The board facts are free. The engine PV is already being computed and stored
for fixes 1 and 2, so fix 3 adds no new engine time. The model call is one per
position, offline, at tag time — never on a request.

## Open questions for Mohit

1. **Prove-or-drop, or prove-or-generic?** I recommend prove-or-drop: a
   position we cannot explain is not a teaching position. It shrinks the pool.
2. **Does this replace the `reason_options` step**, or sit after it? The reason
   step asks him how he picked; the lesson tells him what was there. They
   answer different questions and I think both stay, but it is two screens.
3. **Pin as well as skewer**, or skewer first? Pin is 9,056 tagged positions
   against skewer's 4,546, and the pin card does not have the same falseness
   problem, so there is less to fix there.
