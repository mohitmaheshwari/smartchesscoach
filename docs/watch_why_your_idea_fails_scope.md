# Watch with Coach: "your idea, and why it doesn't work" — scope

Status: DRAFT, awaiting Mohit's sign-off. No code until signed.
Asked for by Mohit, 2026-12-08, on game 227b774d, move 22 (Nde5).

## 0. Existing surfaces audit

**What already touches this need**

1. **Watch with Coach** (`backend/services/watch_session/`). It finds every costly move
   (scope 9.8) and plays out the line that punishes it. `lines.py:34` checks that line for
   four board facts: mate in one, fork, skewer, free piece. The writer may only say what
   those facts and the engine line hold; a code check and a model check confirm each
   sentence before it is shown. **It has no fact about why the student's own idea failed.**
   On move 22 it can say "dxe5 wins a knight", but it cannot say "you thought the pawn
   was stuck, and it wasn't".
2. **Game review captions** (`caption_facts.py`) have several pin facts
   (`_is_pinned_against_target`, `detect_relevant_king_pin`). They describe a pin that
   exists. None asks whether a pin the student relied on actually holds.
3. **Review tap reflection** (`review_tap_reflection.py:619`) says "X breaks the pin, so
   your piece guards again". That is the opposite case: the student's own piece was
   pinned.
4. **Detector catalogue** (`backend/data/detector_board.json`): CG-08-08 Relative pin is
   SHADOW, CG-13-25 Counterattack recognition is WAIVED, CG-08-20 Zwischenzug is WAIVED.
   Mohit's example is exactly those two ideas together: a relative pin that a
   counterattack breaks. Neither row reaches a player today.

**Overlap:** the line walker, the writer and the checks already exist, and the pin
geometry exists in caption_facts. **Real gap:** nothing checks whether the reason a
move looked safe is true.

**Decision: EXTEND Watch.** Add one new board fact to Watch's line check, and let the
writer use it. No new page, no new detector family. This fact is also the first proof
behind CG-08-08 and CG-13-25, but promoting those rows is not part of V1.

## 1. What it is

When a student plays a move that only looks safe because an enemy piece seems stuck,
the coach explains, in two or three short sentences, why the student thought it was
safe and why it isn't. The board shows the moment both threats exist at once. The
student learns the idea ("a pinned piece can still take if taking makes its own
threat"), not just the move that was better.

## 2. What the user sees

Watch with Coach, stop 3 of 6, game 227b774d, after 22...Nde5:

```
┌──────────────────────────────────────────────────────────────┐
│  Move 22 · Nde5                                  Stop 3 of 6  │
│                                                              │
│  [board: after 23.dxe5 — red arrow d8→d1, red arrow e5→f6]   │
│                                                              │
│  You put your knight on e5 because the d4 pawn looked stuck. │
│  If it moves, your rook takes their queen.                   │
│                                                              │
│  But dxe5 takes your knight and attacks your queen.          │
│  Now both queens are under attack. Take theirs, and they     │
│  take yours. You are left a knight down for a pawn.          │
│                                                              │
│  Remember: a stuck piece can still take if taking makes      │
│  its own threat.                                             │
│                                                              │
│  [ What they played ]  [ Why it fails ]        [ Next → ]    │
└──────────────────────────────────────────────────────────────┘
```

Checked on the board (this session): after Nde5 the d4 pawn is the only White piece
attacking e5; dxe5 opens the d-file so Rd8 attacks Qd1, and the e5 pawn attacks Qf6.
Stockfish depth 20 gives dxe5 as White's best reply, and Nxe5 as Black's best answer,
about four pawns down. The final sentence would be checked against that line before it
is shown.

## 3. In scope (V1)

- One new board fact in Watch's line check, "the pin did not hold": the student's move
  sits where an enemy piece can take it; that enemy piece looks pinned (if it moves, the
  student wins something bigger behind it); but its capture attacks a student piece worth
  as much or more, or gives check.
- The fact fires only when the engine's punishing line starts with that capture.
- The writer gets the fact as three plain items: what looked stuck, what the capture
  attacks, what the student is left with. The writer words them; it adds no chess.
- The code check and the model check confirm every sentence against the fact and the
  engine line, as for the four existing facts. A sentence they can't confirm is held.
- The board frame shows the position after the capture with both threats as red arrows.
- A "Remember" line naming the idea in plain words, no chess term required.
- Tests built on the 227b774d move 22 position and at least two other real positions.
- Rebuild 227b774d and the stored Watch sessions where the fact fires.

## 4. Explicitly out of scope (V1)

- Other "your idea failed" patterns: a defender pulled away, a piece that is attacked
  and also defending something, an in-between move. Each needs its own board check;
  they come after this one is proved.
- Game review captions and the coach conversation. Watch first; the same fact can feed
  them later.
- Promoting CG-08-08 or CG-13-25 in the catalogue. That needs the recall gate run on
  independent labels, a separate piece of work.
- Guessing what the student was thinking from anything other than the board. The
  "because it looked stuck" sentence is only said when the pin is really there.
- Any change to which moves become stops.

## 5. Success criteria

- **Truth:** a blind read of every stop where the fact fires (or all of them, if fewer
  than 30) finds every sentence true on the board. One false sentence fails V1.
- **Simple enough:** Mohit reads five of them and judges each one easy to follow for a
  1200 player.
- **Coverage:** on the stops where the board says the pin broke, the coach says so on at
  least 90%, rather than only "dxe5 wins a knight".
- Not measured in V1: whether students make this mistake less often. Too few Watch
  sessions exist to detect a change.

## 6. Open questions

- **How often does this happen?**
  Why unresolved: not measured yet.
  Unblocking step: run the board check over the costly moves in stored games (a research
  job in a throwaway container), and report the count with its uncertainty.
- **Should "worth as much or more" include check and mate threats, or only material?**
  Why unresolved: depends on how often each shows up.
  Unblocking step: the same measurement, split by kind.
- **Should the frozen frame be the main board or a small inset?**
  Why unresolved: Mohit's call on the look.
  Unblocking step: screenshot both on phone and desktop and show Mohit.

## 7. Pre-code requirements

- Mohit signs off this document.
- The frequency measurement in section 6 has run and been reported.
- The board check finds the 227b774d move 22 case and at least two other real cases,
  each confirmed by Stockfish, before the writer is touched.
- No open PR or branch touches `watch_session/lines.py` or `writer.py` (checked again
  just before the first edit).
