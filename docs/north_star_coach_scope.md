# The coach that understands the student — scope and living checklist

Signed off by the product owner in chat, 2026-12-09 (the North Star Complete
Execution Mandate). Written into scope and built in the same cycle, per the
standing rule that his direction in chat counts as signoff.

This document is both the scope for Milestone A + B and the **living
implementation checklist** the mandate's §20 asks for, so the broader vision
stays visible while individual defects get fixed.

---

## 0. Existing surfaces audit

Done by measurement against production (read-only), 2026-12-09.

### What already exists for "what the coach knows about a student"

| Store | Reads games? | Coverage | Read by the AI coach? |
|---|---|---|---|
| `player_coach_files` | **yes** (openings, habit, axes, last game, sitting) | **60 of 60** accounts with >=20 analysed games | **no** |
| `reflection_sessions` | no — things he typed | **1 of 60** | yes |
| `player_accepted_causes` | no — a form he filled | **1 of 60** | yes |
| practice attempts | no — our own exercises | 0 of 60 | yes |
| `focus_bridge` objective | partly | — | yes |

`StudentContext` (`services/coaching_conversation.py`) has nine fields. Eight
are fed from things the student **said or did inside our product**. Only
`rating` comes from anywhere else. So for 59 of 60 real students the coach's
entire understanding is their rating — while a file built from their games
sits unread beside it.

That is the defect this milestone fixes, and it is exactly mandate §5: *"Do
not make student understanding dependent on completing questionnaires."*

### Does the game-derived file actually differentiate students?

It has to be asked, because on 2026-12-07 the detector catalogue was measured
firing the same three rows for 5 of 5 students across 1,220 Elo. Measured
across all 70 coach files that carry a habit:

- **5** distinct habits, **6** distinct rule sentences.
- Skewed: 37 destination-safety, 25 ignored-king-attack, 5 missed-mate,
  2 missed-fork, 1 missed-skewer. **62 of 70 (88.6%) sit in two buckets.**
- Openings, last-game read, per-axis rates and habit `moments` (real FENs
  from the student's own games) are **fully per-student**.

**Honest reading:** the habit alone gives weak separation. The teaching must
rest on habit *plus* openings *plus* peer comparison *plus* his own moments.
Claiming the habit personalises the coaching would overstate it.

### Decision: EXTEND

No new store, no new detector, no new architecture. `StudentContext` learns to
read the store that already reads games. Mandate §16 is explicit: *"Reuse the
existing StudentContext and memory capabilities. Do not create a new
architecture simply because several existing stores exist."*

---

## 1. What it is

The coach stops being a stranger to anyone who has not filled in a form. It
reads the student's games — what they open with, the mistake that keeps
costing them, how they compare with players of their own strength, and what
happened last time they played — and it coaches from that.

Two students with different games get a genuinely different objective, a
different explanation of why, and different practice. Not different wording
around the same lesson.

The coach also keeps straight what it actually knows: what it **saw in the
games**, what the student **told it**, and what it is only **guessing**.

## 2. What the student sees

A student who has never answered a single question now gets, in Game Review
and Play With Coach:

```
  Coach, before:
    (knows: rating 1163)
    "Let's look for what you can win here."

  Coach, after:
    (knows: rating 1163; plays e4 and Nf3, brings the queen out early;
     keeps leaving pieces where they can be taken, 37 moments, his own
     games; answers threats about as well as his peers)

    "You bring the queen out early — that's three games now with Qh5
     or Qg4. It wins games at this level, and it's also how pieces end
     up where they can be taken. Before you let go of this one, look
     from the square it lands on."
```

And the student missing **mates** gets a different objective from the student
missing **skewers**, instead of both getting
*"look for what you can win — a capture, a fork, a check that gains."*

## 3. In scope (this cycle)

- `StudentContext` gains game-derived understanding, read from
  `player_coach_files`: what he plays, the recurring habit with its own
  plain-English rule, how he compares with similar-rated players, his last
  game, and his own example positions.
- `describe_student` renders each with its provenance stated, so the AI never
  reports a guess as something observed.
- The objective prefers the habit's own specific rule over the four-bucket
  focus text, so the missed-mate student and the missed-skewer student are
  taught differently.
- Works when the coach file is missing or partial; a coach that knows less is
  still a coach.
- Demonstrated on two real student profiles from production.

## 4. Explicitly out of scope (this cycle)

- No new detector, prover, depth experiment or corpus reprocessing (mandate
  §18, and the owner's decision of 2026-12-09 closing the tactical-
  verification milestone).
- No new understanding store. Eight already exist.
- No statistical significance test, confidence interval or minimum game count
  as a gate on coaching.
- No broadening of production access: the conversation pilot stays restricted
  to the owner.
- Watch With Coach, Coach Chat and Progress personalisation — Milestones D
  and E, next cycles.
- The `OPENING_GAMES = 60` cap on the coach file stays as it is; raising it is
  a separate, measured change.

## 5. Success criteria

- The coach's read is non-empty for **60 of 60** accounts with >=20 analysed
  games, where today it is 1 of 60.
- Two real students produce **different** objectives, different briefings and
  different example positions — shown side by side from production data.
- No sentence the coach says about a student is ungrounded: every claim in the
  briefing names the store it came from and whether it was observed, reported
  or inferred.

## 5a. What reading the real output caught

Fixtures passed while the briefing was wrong. These were all found by
rendering the actual text for two production students and checking it against
the store, which is the only reason they are not live:

| Defect | What the coach was told | The truth |
|---|---|---|
| Count taken from an examples array | "Missing checkmates, 2 times" | 6 times, in 2 of his last 30 games |
| Denominator was a flat cap | "read from 600 of his games" | 60 analysed games (`source.games` is 600 for every user) |
| Openings not deduplicated | "e4 Nf3 as white; e4 Nf3 as white; e4 Nf3 as white" | one line, three slips in it |
| Objective text and practice disagreed | rule about checks, filed under `king_safety` | filed under `missed_tactic`, where its words came from |
| Card headline preferred over the move | "One move decided your last game." | lost; Kh8 played, Kh7 better |

The third and fourth were introduced by this change. The 60-game cap is a
real limitation and the coach is now told about it in words rather than left
to assume it has seen everything.

## 6. Open questions

- **Does the habit's 88.6%-in-two-buckets skew reflect real chess or a
  detector artefact?** Unresolved. It is consistent with destination-safety
  being the one impression that survived scrutiny on 2026-12-08, so it may
  simply be true of sub-1500 play. Unblocking step: the owner's own coaching
  experience, per his instruction that the next decisions follow it.
- **Is the early-queen tendency a preference or a weakness?** Unresolved, and
  the mandate says preferences are not automatically weaknesses. Unblocking
  step: ask the student, once, where the answer changes the teaching.

## 7. Pre-code requirements

- [x] Production read-only tunnel reachable (`127.0.0.1:27018`).
- [x] Coverage measured, not assumed (60 of 60 vs 1 of 60).
- [x] Differentiation measured, not assumed (5 habits / 6 rules / 70 files).
- [x] No open PR or branch touches the five target files
      (`git log HEAD..origin/{working-code,claude/watch-with-coach}` empty;
      PR #1 `latest_code` touches none).
- [x] Owner signoff: the mandate itself.

---

# Living implementation checklist — the whole mandate

Status at 2026-12-09. `[x]` built and verified; `[~]` partly there; `[ ]` not
built. Nothing here is marked done because a backend exists or a test passes
(mandate §19).

## Milestone A — understand the individual
- [x] A store that reads the student's games exists and covers 60 of 60.
- [x] The AI coach reads it. **(this cycle)**
- [x] Observed / reported / inferred kept distinct in the briefing. **(this cycle)**
- [x] Strengths. **Corrected 2026-12-09:** an earlier draft of this document
  claimed `recent_strengths` was fed by our own practice attempts and so was
  empty for 59 of 60. That was an inference and it was wrong. It reads
  `db.move_observations` (`services/objective_practice.py:1146`), the
  game-derived corpus, and it produced three real board-checked strengths for
  each of the two students sampled. It already worked.
- [x] Strengths measured against the student's own level, both directions.
  `worse_than_peers` existed; `better_than_peers` did not, so the coach could
  find fault and never merit. **(this cycle)**
- [ ] Playing preferences as a first-class read (`move_activity_class` is
  validated at AUC 0.908 and still unread by the coach).
- [ ] Situational performance (time pressure, winning/losing positions).

## Milestone B — teach differently
- [x] The objective is specific to the student's habit, not the four-bucket
  category — as the **words** of the objective. Which objective is decided by
  the canonical focus, see below. **(revised 2026-12-09)**
- [x] **Real coaching interactions demonstrated**, not generated context.
  Two students, the same difficulty type (`destination_safety_exact` fired for
  both, so the difference is the evidence and not the position), real model
  calls, labelled demonstration replies changing the next act. Output and
  provenance in
  `coach_read_baseline/student_understanding/EVIDENCE_REPORT_ITEM4_ITEM5.md`.
  **(this cycle)**
- [~] Two real students get different objectives. **Revised, and the revision
  matters.** The habit was overriding the canonical focus for 59 of the 61
  students who have one, and disagreeing with it for 34 of 60 — so the
  objective a student was taught was not the objective practice would serve.
  The focus now decides *which* objective; the habit decides the *words*. The
  consequence is that two students on the same focus now receive the same
  objective sentence and differ through habit, pace and circumstance evidence.
  Making the objective itself differ per student is a change to the focus
  engine's assignment, not to the coaching context — **owner's call, not
  taken.**
- [x] Different *practice*, and the taught objective is the practised one.
  `king_safety` → `opponent_threats` via `OBJECTIVE_ALIASES`; served for both
  sampled students from positions in their own games; `AGREE: True` for both.
  **(this cycle)**
- [ ] Different teaching *approach* (explain vs demonstrate vs ask) chosen
  from what has already failed for this student.

## Milestone C — improve practical behaviour
- [~] The ten-stage loop runs for one objective, owner only. Stages 1-8 ran;
  nothing yet reads a later game for stage 9.
- [ ] The loop demonstrated for a non-tactical need.

## Milestone D — connect the surfaces
- [x] Game Review and Play With Coach share one `StudentContext`.
- [x] Watch With Coach consumes a student slice — two already-student-facing
  strings only, never a chess claim, never in beat 1.
- [x] Coach Chat reads it. Built on `coach-chat-student-context`, **not deployed**.
  The panel had been mounted nowhere; it now sits under the Play With Coach
  column for every student. Every answer is checked before it is sent
  (`services/coach_chat.py`), and a refused one falls back to checked facts.
- [ ] Learn / practice recommendations driven by it.

## Milestone E — make the relationship visible
- [~] Progress rebuilt on chances; does not yet show what the coach knows.
- [ ] Home shows the current objective and why it was chosen.

## Release blockers as of 2026-12-09
1. A move attributed to the wrong side is not verified. A real model call said
   "your opponent can play Bxf3" where `Bxf3` is illegal for White in that
   position; the move-name whitelist passed it because `Bxf3` was legal for
   *Black* one ply earlier. Deterministic to close, **not built** — it would be
   the third verifier arm in two days and the reviewer asked for no further
   tactical-verification refinement without a concrete defect. The defect is
   concrete; the decision to build it is the owner's.
   **Built 2026-12-09** (approved by the coordinator), on the same branch:
   `narrator_claim_verifier._check_move_side`, pinned by
   `tests/test_move_side_claim.py`. Not deployed.
2. Surfaces unconnected: Learn, Home, Progress (Coach Chat: see above). The largest
   remaining work and the schedule risk for December 11.
3. Stored coach files still carry the superseded king-safety rule; the
   corrected text reaches a student only after a rebuild (`routes/home.py:450`
   is the read path). A forced rebuild for the pilot has not been run.
4. Nothing from this cycle is deployed. One integrated deploy, after the full
   suite, not per-correction.
5. 32 undefined-name hits across `services/ routes/ coach_play/ scripts/`
   (pyflakes), each a latent NameError. Two confirmed false positives. This
   class is how the Game Review coach was silently broken since `a18083f3b`;
   a pyflakes gate in CI would close it. Filed, not taken on.

## Standing constraints
- Pilot restricted to the owner. Not broadened without approval.
- Chess facts stay deterministic; meaning stays reasoned.
- Every claim about a student carries its provenance.
- The objective the coach teaches must be an objective practice can serve.
  Pinned by `tests/test_student_game_read.py::
  test_every_objective_the_coach_can_teach_can_be_practised_or_is_named`.
