# Confidence on the drill — scope

Status: **awaiting Mohit's signoff.** No code written.
Path chosen by Mohit 2026-12-02: **EXTEND the existing drill**, not a separate probe bank.
Written 2026-12-02, revised 2026-12-03.

---

## 0. Existing surfaces audit

Run before anything else, and it inverted the plan. Everything I was about
to specify already exists; one thing does not exist anywhere.

### What already touches this need

| Surface | Route | What it already does |
|---|---|---|
| `MotifFindDrill.jsx` | `/training/find/:motif` | Board, one question, taps, verdict after. Live. |
| `motif_drill_service.py` | `/api/training/motif-drill/*` | Serves and grades those positions. **The whole item pipeline.** |
| `topic_practice_themes.py` | `/training/theme/:topic` | Rating-banded Lichess selection by theme. |
| `PrescribedTraining.jsx` | `/training/pattern/:pattern` | Pattern puzzle training. |
| `CalculationTest.jsx`, `ReplyCheck.jsx` | `/calculation-test`, etc. | Other ask-a-question surfaces. |
| `diagnostic_sessions` | `/diagnostic` | The older diagnostic. 49 sessions, 33 users, median 1 answer. |
| `ProbeSession.jsx` | `/probe` | What I built 2026-12-02. Live, **no link from anywhere**. |

### What each already provides, at render-output level

Read from the code on 2026-12-02, not inferred:

- **Engine margin gate.** `motif_drill_service.py:71` — `SERVE_GATE_CP = 100`.
  A position is served only when the stored answer clears the next move by
  100cp. This is the gate I was going to build for the probe.
- **Tie tolerance.** `motif_drill_service.py:75` — `ACCEPT_MARGIN_CP = 50`.
  A different move that answers the printed question is accepted when it
  does not hand over material. **This is the exact fix for the `Rcxd1+`
  and `Ke2` problem the probe hit on Mohit the same day.**
- **Difficulty matched to the player.** `motif_drill_service._rating_for`
  resolves his rating; `topic_practice_themes.mongo_query` applies
  `rating_window(rating)` to the Lichess query.
- **His own positions first.** `motif_drill_service.py:5` — three sources
  in a fixed order, own games first "because he was there", Lichess last
  because it is effectively unlimited.
- **Commit before reveal.** The drill already takes the move AND the
  reason in one POST and reveals the answer only in that response. The
  property the confidence tap needs is already there.
- **The printed question matches the grader.** `lesson_question_spec`
  exists to stop a card asking one thing and grading another.

### What exists nowhere

Grepped every page under `frontend/src/pages`. The only surface that asks
a player how sure they are, per position, before showing the verdict, is
`ProbeSession.jsx`. `Reflect.jsx` asks about the plan before a game,
which is a different quantity.

**Confidence captured before the answer is revealed is the one genuinely
new thing the probe has.** Everything else it does, the drill does better.

### The overlap, honestly

| | motif drill | probe bank (today) |
|---|---|---|
| Engine margin gate | `>= 100cp` | **none** |
| Tie tolerance | `50cp` | **exact string match** |
| Difficulty matched to player | yes | **no** — 872–2088 for everyone |
| Own positions first | yes | **no** — Lichess only |
| Measured consequence | — | 36 of 180 items usable for a 1177 player |

### One correction the audit earned, against me

`motif_drill_service.py:145` exempts Lichess puzzles from the serve gate
on purpose: *"a Lichess puzzle ships with a uniquely winning
solver-checked line, which IS this gate."*

Measured at depth 20 on 2026-12-02, that claim is **true of the solver's
move and false of the opponent's reply**:

- `moves[1]`, the solver's move — **40 of 40** are the engine's best,
  median margin 711cp, minimum 298cp. The exemption is justified.
- `moves[2]`, the opponent's reply — **27 of 37** best, and **18 of 37**
  have a margin under 50cp. The exemption does not hold.

The drill only ever uses `moves[1]`. The probe built 60 items on
`moves[2]`. The broken item type is mine, not a gap in the drill, and the
drill's assumption survives — narrowed to the solver's move.

### Decision

**EXTEND.** Confirmed by Mohit 2026-12-02.

---

## 1. What it is

Before the drill tells you whether you were right, it asks how sure you
are. One more tap on a screen you were already using.

That one tap records something a game record cannot hold. A PGN shows the
move you played. It cannot show whether you were certain or guessing —
and "he goes wrong when he is sure" and "he goes wrong when he is
guessing" are different problems with different fixes. The first needs
interrupting; the second needs teaching. Today we cannot tell them apart
for anybody.

Nothing else changes. The same positions, from the same three sources,
his own games first, at his own level, gated the same way.

## 2. What the user sees

The drill today, on `/training/find/skewer`:

```
  Find the move that attacks the line.
  ┌────────────────┐
  │                │   you drag a piece
  │     board      │
  │                │
  └────────────────┘
  Why does it work?
   ( ) it wins the piece behind
   ( ) it forces the king to move
   ( ) it defends the pawn
                                    → verdict appears
```

With this change, one step is inserted before the verdict:

```
  You played Rd1 — it wins the piece behind.

  How sure are you?
   [ Not sure ]   [ Fairly sure ]   [ Certain ]

  I'm not sure  ·  Skip this one          ← on every question, always

                                    → verdict appears
```

Three buttons, not a slider: a slider invites a default, and a default is
not a judgement. "I'm not sure" and "Skip" are offered on every question
without exception — offering them only on hard ones would itself be a
hint.

**What the player sees afterwards is deliberately NOT in this mockup.**
Mohit's call on 2026-12-02: measure first, design the readout later. See
Open Question 2.

## 3. In scope (V1)

- A confidence step in the motif drill (`/training/find/:motif`) and
  themed practice (`/training/theme/:topic`), between the committed
  answer and the verdict.
- Three choices. "I'm not sure" and "Skip" on every question.
- `confidence` added as one optional field on the existing
  `POST /api/training/motif-drill/attempt` payload, carried into `grade()`
  and stored on the attempt in `puzzle_attempts`.
- The server — not the client — records that the confidence arrived
  before the verdict. It can, because it already arrives in the same
  request that produces the verdict. No client-supplied
  "before_feedback" flag; that would be the client vouching for itself.
- A question answered without a confidence is still stored and still
  graded. It is simply not calibration evidence.
- `CG-24-02` (confidence calibration) reads drill attempts instead of
  probe attempts. Its existing floor of 8 graded decisions stays.
- **Delete the 60 `moves[2]` probe items.** Measured broken: 18 of 37 have
  a margin under 50cp, 10 of 37 do not even name the engine's best move.
- Retire `/probe` and `backend/data/probe_items.json` once the drill
  carries the tap. The 40 `board_move` items were sound (40/40
  engine-best) but duplicate what the drill already serves better.

## 4. Explicitly out of scope (V1)

- **A player-facing verdict screen.** Deferred by Mohit: measure first.
- **Maia for distractor selection.** `/opt/chessguru/human_chess` on the
  server is empty — verified 2026-12-02. No weights, so nothing to run.
  Local `backend/maia2_models/rapid_model.pt` exists for research only.
- **Maia at a higher level as the target move.** Measured 2026-12-01:
  Maia's top move at the player's own level equals its top move at +400
  on 426 of 479 positions (89%), and the own-level move is worse by 100cp
  or more in only 7 of 479 (1.5%). Measured 2026-11-13 on 55 players, the
  same hypothesis beat both controls in 2 of 51 cases. Not built until
  that changes.
- **`CG-15-06` "what is their strongest reply".** Needs its own
  engine-gated item build, because `moves[2]` does not carry the truth.
- **`CG-15-08` candidate generation.** Zero items have ever existed.
- **Merging exercise evidence with game evidence.** Permanently out.
  `merge_with_game_evidence` raises on purpose: what he can do when asked
  and what he does when nobody asks are different quantities, and the gap
  between them is the finding.
- **Solving distribution.** See Open Question 1. This change does not get
  more players to the drill and does not pretend to.

## 5. Success criteria

**The dominant fact, measured 2026-12-02:** the drill received **76
answers from 2 users in the last 14 days** (177 from 3 users in 30 days),
while **39 users played a game in the last month**. Extending the drill
reaches 2 to 3 people.

So V1 cannot be judged on how much confidence it collects. It is judged
on two things only:

1. **The tap does not cost answers.** Drill answers per session, and
   answers per active user per week, must not fall against the 14 days
   before release. This is the real risk: the drill is already 3 taps
   (move, reason, verdict) and this makes it 4, on a surface whose median
   session elsewhere is 1 answer.
2. **The evidence is sound when it exists.** Every stored confidence is
   recorded as pre-verdict by the server, and `CG-24-02` either fires on
   a real floor of 8 graded decisions or abstains with its reason stated.
   No padded denominators — the probe's one firing row collapsed on
   2026-12-02 when two bad items were removed, and that must not recur.

Explicitly **not** a success criterion: the number of players who get a
calibration verdict. With 2 to 3 active drill users, any such target
would be a distribution target wearing a feature's clothes.

## 6. Open questions

**1. Does distribution come before this?**
- *Why unresolved:* the drill reaches 2–3 users while 39 play games. The
  review delivery chain is separately known dead — 20,781 in-app
  notifications with none ever read, push removed, the digest sender
  blocked by Zoho 550. A perfect confidence tap on a surface nobody opens
  collects nothing.
- *Unblocking step:* Mohit decides whether V1 ships as a cheap correct
  change that waits for traffic, or whether getting players to the drill
  is the prior piece of work.

**2. What does a player see once they have enough answers?**
- *Why unresolved:* deferred by Mohit 2026-12-02 — measure first.
- *Unblocking step:* ship the tap, then read the first 8-decision
  calibrations and decide what is honestly sayable. Any text goes through
  `caption_pipeline.py`; the pre-commit caption guard blocks bespoke
  prose outside that layer.

**3. Does the fourth tap reduce answers?**
- *Why unresolved:* no data. The drill is at 3 taps now.
- *Unblocking step:* measure criterion 1 above for 14 days. If answers
  fall, the fallback is to ask confidence on a sample of questions rather
  than all of them — which costs statistical power, so it is a fallback
  and not the plan.

**4. Three choices, or two?**
- *Why unresolved:* three is carried over from the probe without evidence
  that a 1200-rated player distinguishes "fairly sure" from "certain".
- *Unblocking step:* `/lock-via-data` once there are enough decisions to
  look at the bin histogram. Until then three stands, because collapsing
  bins later is possible and splitting them later is not.

## 7. Pre-code requirements

1. **Mohit signs off on this document.** Hard gate.
2. `/lock-via-data` on the numeric decisions: the "does not cost answers"
   threshold in criterion 1, and the bin count in Open Question 4.
3. Confirm `puzzle_attempts` readers tolerate a new optional field
   without a migration — a sample doc carries `correct, created_at,
   moves_tried, puzzle_id, time_taken_ms, user_id, weakness_type` and 847
   docs already exist in mixed shapes.
4. Confirm `CG-24-02` can read `puzzle_attempts` without loosening its
   own floor of 8 graded decisions or its pre-verdict requirement.
5. `/audit-pre-code` before the first file.
