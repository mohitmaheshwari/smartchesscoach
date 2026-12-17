# Opening and trap teaching inside Play with Coach 2 — scope

Asked by Mohit, 16 Dec 2026: *"I like play-with-coach2 much more than
play-with-coach, but I want the opening and trap teaching and all but adaptive
to what player really knows there, can we build that in coach2 and remove
coach1 entirely where it is referenced."*

Read at `working-code` 673ce7b6a. Re-checked against 5a41668cc (Release 146):
`git diff --stat` over every file named here printed nothing, so R146 changes
none of it. Re-checked again at `e18676bc0` (Release 147, live 17 Dec) — see
**What changed since 16 Dec** below, which is the part to read first if you read
this document before.

Status: **Sections 0-7 are written, against Mohit's three decisions of 16 Dec
(below). No code has started and none starts until he signs off.**

If you are reading this to judge it, the four things Mohit said he would judge
sit here: teaching quality in **What changed since 16 Dec, item 4** and section
3; natural interaction in section 2; personalization in decision 3 and section
3; integration with coach memory in item 3 and section 3.

---

## What changed since 16 Dec

Four things moved under this document. Checked in the code, 17 Dec.

**1. Piece 1 gets easier, and is no longer a code change.** R147 is live
(`e18676bc0`). `page_two_on_for_email` now accepts `all` in `PAGE_TWO_EMAILS`
and reads it through the same helper as the role rollouts
(`focus_bridge._role_matches:101`), so "everyone" is spelled one way on every
gate. But the default list is still the two accounts, and that function's own
docstring records the decision that the gate stays shut for now. So piece 1's
rollout becomes **setting one value**, not editing a route — and the thing
standing between every student and the coaching page is still one env value,
not this build.

**2. The door must serve the lead objective, not compete with it.** Step 9
(`objectives-layer 2db16939b`, not merged) gives each student a **lead
objective** — `coaching_objective.lead_objective:542`, held for a week, moved
only by an `objective_lead` event, with the guard that an unmoved reader keeps
the old answer. `coach_selected_review_service.py:354` already calls it so that
surface names the same objective.

   **My answer: yes, the door should prefer candidates that serve the lead,
   and must never displace its day-card step.** Concretely: rank the candidate
   set (section 3) by whether the candidate's topic matches the lead's topic,
   and raise a non-lead candidate only when nothing serves the lead. A coach
   that names the Fried Liver on the door while the lead objective is king
   safety is two coaches, which is the thing the constitution forbids.

**3. Answers already file themselves into the same store, on one ladder.**
`answer_memory.record_answer:108` (`fix-answer-memory 82ecaeaf5`) writes to
`coaching_relationship.COLLECTION` — `coaching_topics`, the same store section 3
names — grading each answer with `evidence_level(correct, help_state):67`:
right alone, right with help, wrong, completed. The join is already handled:
at `:134` it drops `introduced` from the steps when any learning event exists,
"introduced once per topic, whoever introduced it first". So the door writing
`presented` and `introduced` through `cr.record_once()` and the lesson's answers
writing through `record_answer()` are the **same ladder**, not two. The door must
not invent its own event path.

**4. "Identifying a weakness is not teaching it." He is right, and one leg is
missing.** Taking Mohit's test literally — practice, feedback, and a later check
in his own games:

| Leg | In coach2 today | Status |
|---|---|---|
| Practice | the lesson itself: `POST /api/coach/play/teaching/start` with `trap_key`, student plays the moves | **exists** |
| Feedback | `teaching/move` validates each move and the coach answers | **exists** |
| Later check in his games | `coaching_relationship.watch_check()` → `chances()` → `chance_outcome()` | **MISSING FOR TRAPS** |

`chance_field_exists:425` returns true for only six topics — `fork`,
`missed_fork`, `skewer`, `piece_safety`, `opponent_threats`, `missed_tactic`.
**A trap is not one of them.** So a trap lesson would be taught and practised and
then never checked in a real game: the loop Mohit cares about would not close,
and the coach could never say "you stopped falling for it."

   The fix is small and the data already exists — a trap walked into is exactly
   what `trap_exposure.by_trap` records, which is what feeds the door in the
   first place. It needs wiring into `chance_field_exists` / `chances()` as a
   trap chance. **I am adding this to section 3 as part of V1, not filing it:**
   without it the door is naming, not teaching, and this document would be
   promising a loop it does not build.

---

## 0. Existing surfaces audit

### 0.1 What the two pages actually are

| | coach1 | coach2 |
|---|---|---|
| Route | `/play-with-coach` | `/play-with-coach-2` |
| Page file | `frontend/src/pages/CoachPlay.jsx` | `frontend/src/pwc2/CoachPlay2.jsx` (5,151 lines) |
| Who can reach it | every signed-in student | only accounts the page-2 gate opens |
| Outside the gate | — | **redirected to `/play-with-coach`** (`frontend/src/pwc2/index.jsx:10`) |

Verified: both routes are in `frontend/src/App.js` (`:959` and `:964`); the
redirect line is quoted above.

Two things follow that matter more than anything else below.

**First: coach1 is coach2's fallback.** `index.jsx` sends anyone outside the
gate to `/play-with-coach`. Delete coach1 today and that redirect points at
nothing.

**Second: the gate is two email addresses.** `backend/services/page_two.py:27`
sets `DEFAULT_PAGE_TWO_EMAILS = "bhutramohit@gmail.com,coach-test@chessguru.ai"`,
overridable by the `PAGE_TWO_EMAILS` env value. So today coach2 is Mohit's page
and the test account's page. **Not verified from here:** what `PAGE_TWO_EMAILS`
is actually set to on the prod server — I did not read the prod env this
session. Reading it would settle it.

There is also a separate, older switch. The *unified room* (the look Mohit
likes) needs `PWC_UNIFIED_EXPERIENCE_V1_ENABLED=true` and the account's role to
be in `PWC_UNIFIED_EXPERIENCE_V1_ROLES`, default `admin,super_admin`
(`backend/services/pwc_experience.py:55-67`). **Not verified from here:** the
live values. If the live default still holds, a student on coach1 does not see
the unified room at all — they see the old classic screen.

### 0.2 Opening teaching — already adaptive, and coach2 already uses it

This is the finding that changes the ask.

`backend/services/opening_coach.py` (1,884 lines, built 9 Dec) already picks
what to teach from what the student has actually shown. Its own docstring lists
the three things it reads:

- `games` — the student's recent games, one family per game
- `player_coach_files` — measured opening habits: *the same position, the same
  better move, in 3+ games, costly for the student's rating band, and a choice
  rather than a missed tactic*
- `user_opening_mastery` — what the student has studied and practised

It also refuses the claims we do not want: no "you know / you don't know", no
"recurring" from fewer than 2 games, results never a reason.

And coach2 is already wired to it. `frontend/src/pwc2/openingToLearn.js` calls
`GET /api/openings/coach` and takes that recommendation; the "Learn an opening
with me" button on the door (`StartDoor.jsx`, testid `unified-learn-opening`)
opens `OpeningLessonRoom.jsx`, which prefers *the student's own position* when
the plan has one (`pickLesson`, `chapter.objective_key`) and the opening's main
line otherwise.

So for openings, "adaptive to what the player really knows" is largely built
and already reachable from coach2. What I have **not** checked yet is how good
the picks are for a real student — that is a measurement, not a build.

### 0.3 Trap teaching — the real gap

Three separate facts.

1. **The trap lessons exist and are bigger than CLAUDE.md says.**
   `backend/data/traps.json` holds **55 traps across 28 opening families** —
   counted by loading the file, not from the doc. CLAUDE.md says "18 traps";
   that line is wrong. Endgames: `backend/data/endgames.json` holds **6**
   lessons, not the 10 the doc claims.

2. **In the room Mohit likes there is no way to reach them.**
   `frontend/src/pwc2/UnifiedCoachPanel.jsx` contains no mention of lesson,
   trap or endgame — grep returned nothing. The only trap entries into coach2
   are a mid-game warning ("you are walking into a known trap",
   `CoachPlay2.jsx:994-1029`) and a `?trap=` deep link from the Lab page
   (`CoachPlay2.jsx:119-120`). The browse-and-pick list, `LessonPicker.jsx`
   (55 traps + 6 endgames, from `GET /api/coach/play/teaching/catalog`), is
   rendered only inside `CoachPlaySidebar.jsx` — coach1's old sidebar.

3. **Nothing picks a trap from what the student actually walks into.** The
   traps coach2 loads come from `openingGuidance.traps` — the traps that exist
   in the opening being played, for anybody. The signal that would make it
   personal already exists and is computed:
   `backend/services/user_opening_profile.py` writes `trap_exposure.by_trap`.
   Its only reader is `GET /api/openings/profile`
   (`backend/routes/openings.py`) — a page read. **No coaching surface teaches
   from it.** That is the honest centre of this task.

### 0.4 What "remove coach1" really costs

- **79 files** mention `play-with-coach` — 45 under `frontend/src`, 34 under
  `backend` (file counts from `grep -rl`, including tests).
- Coach2 **imports ten of coach1's own components**, so `components/coach/`
  cannot go with the page. From `CoachPlay2.jsx`: `CoachPlaySidebar`,
  `CoachPlaySetup`, `CoachTimelinePanel`, `CommentaryPanel`, `ActiveCoachStrip`,
  `ActiveCoachingCard`, `OpeningPracticeCard`, `PredictMovePanel`,
  `RateMovePanel`, `PlayVsHuman`, plus the hooks `useTeachingMode`,
  `useGuardian`, `usePlayerData`.
- Coach2 also still carries coach1's whole old screen inside itself as the
  `unifiedExperience === false` path (e.g. `CoachPlay2.jsx:4895-4915`).

So "remove coach1 entirely" cannot mean deleting coach1's folder. What can
actually go is the **page** `pages/CoachPlay.jsx` and the route that renders it.

### 0.5 Overlap and genuine differentiation

| | Overlap | Genuinely different |
|---|---|---|
| Openings | Both reach the same opening coach | coach2 asks inside a lesson room; coach1 shows panels |
| Traps | Same 55-trap library behind both | coach1 can browse and pick; coach2 can only be warned, or deep-linked |
| Endgames | Same 6 lessons | coach1 can pick them; coach2 has no entry at all |
| Adaptivity | Openings adaptive in both | Nothing, on either page, picks a trap or endgame from the student's own evidence |

Unacknowledged overlap is what this audit is for, so plainly: **the teaching
content is not missing and the opening adaptivity is not missing. What is
missing is (a) a way into traps and endgames from the new room, and (b) any
pick that uses the student's own trap and endgame evidence.**

### 0.6 Decision — recommended path

**EXTEND, in three separable pieces, in this order:**

1. **Make coach2 the page.** Point the existing `/play-with-coach` route at
   coach2 and drop the page-2 gate for it. One route change, and all 79
   references keep working untouched — no 79-file rewrite. Then
   `pages/CoachPlay.jsx` is dead and can be deleted in its own commit. This
   also matches the standing rule that everything is open to all students.
2. **Give the new room a way in to traps and endgames** — the existing
   catalog, the existing `useTeachingMode` coach2 already imports, surfaced in
   the unified room instead of only in coach1's sidebar.
3. **Make that pick adaptive** — choose the trap from `trap_exposure.by_trap`
   (what this student has actually walked into) and the endgame from the
   student's own games, the same way `opening_coach.py` already chooses an
   opening objective. This is the only genuinely new build.

Piece 1 is small and reversible. Piece 3 is the product. Piece 2 is the bridge
between them.

**Not recommended:** rewriting references in 79 files, or deleting
`components/coach/`.

---

## Open question for Mohit before sections 1-7

Piece 1 flips every student from the old screen to the new room in one step.
That is the change with real blast radius, and it is a product call, not mine.
The alternative is to open coach2 to a small list first (`PAGE_TWO_EMAILS` is
already an env value, so no code), watch it, then open it to all.

---

# Mohit's decisions, 16 Dec 2026

1. **Rollout: all students in one step.** Point `/play-with-coach` at coach2 and
   delete the old page.
2. **Trap pick: the traps they walked into** (`trap_exposure.by_trap`).
3. **The pick is not a fixed rule. The AI chooses, it varies, and the system
   remembers.** Mohit's words, answering 6.1: *"I would need AI to adapt it
   randomly and store it what is taught and learnt, you know??"*

Answer 3 replaces the three options 6.1 offered. It is not a fallback ladder.
It says: the coach decides what to teach this student next, the choice is not
the same thing every time, and every lesson taught and every sign of learning
is written down so the next choice knows about it.

**The one line that answer 3 does not change:** the AI picks *among* lessons the
student's own data supports, and never invents the chess. It chooses which of
the real candidates to raise and how to say it; the trap name, the square, the
count and the line all come from the library and the board, checked before the
words are shown (standing rule: the LLM writes English, never chess). "Randomly"
means the student does not get the same lesson read back at them on every visit
— not that the coach picks a lesson their games do not point at.

Sections 1-7 are written against all three answers.

---

## 1. What it is

Today a student opens Play with Coach and gets the old screen. The coach can
warn them mid-game that a trap is coming, but there is no way to say "teach me
this". The 55 trap lessons and 6 endgame lessons that exist can only be reached
from a browse list on the old page.

After this change there is one Play with Coach — the new room — and the coach
opens it by naming one thing to teach, in its own words, drawn from this
student's own games. Not a list of 55. One thing, chosen by the coach.

The coach does not pick it from a fixed rule. It looks at what this student's
games point at, at what it has already taught them, and at whether they showed
they learnt it — and then it picks, varying what it raises so the same student
does not get the same line read back on every visit. What it teaches and what
the student shows afterwards are both written down, so the next visit starts
from what happened and not from scratch.

The opening side already works this way. This gives traps the same treatment,
gives the coach a memory of the teaching, and makes the new room the only room.

## 2. What the user sees

The door, for a student whose games show a trap (S09's real data, 4 fires):

```
┌─────────────────────────┬──────────────────────────────────┐
│                         │  ♞  Your coach                   │
│                         │                                  │
│      [ the board ]      │  Twice now the Fried Liver has    │
│                         │  caught you on f7. Want to look   │
│        You ● white      │  at it before we play?            │
│                         │                                  │
│                         │  ┌────────────────────────────┐  │
│                         │  │          Start             │  │
│                         │  └────────────────────────────┘  │
│                         │                                  │
│                         │   Show me the Fried Liver        │
│                         │   Learn an opening with me       │
│                         │   Just a game                    │
└─────────────────────────┴──────────────────────────────────┘
```

A trap they walked into is one candidate, not the only one. For a student with
no trap in their games — which is six of twelve in the cohort, including all
three demo students (6.1) — the coach raises whatever else their data does
support: a trap that lives in an opening they actually play, or an opening idea
the opening side already picks. If nothing is supported, there is no line. No
"you have no traps" message, no empty state, no padded list.

On a second visit the coach does not repeat itself. If it taught the Fried Liver
last time it says so and moves on, or asks whether it stuck — because the
teaching is written down (section 3), so it knows.

The words are the coach's. The trap, the square and the count come from the
student's own analysed games, and the line is checked against the board before
it is shown.

## 3. In scope (V1)

- `/play-with-coach` renders coach2. The page-2 gate no longer decides who sees
  Play with Coach.
- `frontend/src/pages/CoachPlay.jsx` is deleted, in its own commit, after the
  route change is proved.
- `frontend/src/pwc2/index.jsx` stops redirecting to `/play-with-coach` (the
  redirect would otherwise point at itself).
- One new backend read: the trap this student has actually walked into, from
  `trap_exposure.by_trap`, resolved to a `practice_key` the teaching engine
  already accepts (`POST /api/coach/play/teaching/start`, `trap_key`).
- **The candidate set, not a rule.** The door assembles every lesson this
  student's data supports — traps they walked into, traps in the openings they
  play, the opening idea the opening side already picks — and hands that set to
  the coach to choose from. One is raised. The rest are not shown.
- **The choice varies.** A lesson already taught and not yet shown learnt is not
  raised again the same way; a lesson shown learnt is not raised again at all
  until the watchlist says it slipped. What makes it vary is the memory below,
  not a random number.
- **What is taught and what is learnt is written down — into the store that
  already exists.** `coaching_topics`
  (`backend/services/coaching_relationship.py:46`) is one document per (student,
  topic) holding a timestamped list of lifecycle events. It already carries the
  vocabulary this needs: `presented`, `practice_started`, `practice_completed`
  for the teaching, and the `LEARNING_EVENTS` ladder — `introduced`,
  `practised_with_help`, `shown_independently`, `recalled`, `applied_in_game`
  (`:91`) — for the learning. It already has the Play-with-Coach hook:
  `pwc_started()` (`:1065`) writes `practice_started` against the topic a lesson
  belongs to, and `pwc_completions()` (`:1092`) closes it. **No new collection.**
  V1 writes `presented` when the door names a lesson and `introduced` when the
  student opens it, through the existing `record()` / `record_once()`.
- **The pick reads that store.** `read_topics()` (`:741`) and `knows_idea()`
  (`:541`) already answer "have we taught this, and did they do it alone?"
  The door calls them before it chooses.
- **The pick serves the lead objective.** The candidate set is ranked by whether
  a candidate's topic matches `coaching_objective.lead_objective()`; a candidate
  that does not serve the lead is raised only when none does, and the door never
  displaces the lead's day-card step. One coach, one objective.
- **A trap gets a chance field, so the loop closes.** `chance_field_exists()`
  (`coaching_relationship.py:425`) covers six topics and no trap, so today a
  trap could be taught, practised, and never checked in a real game. V1 adds
  the trap case, fed by the `trap_exposure.by_trap` rows the door already reads,
  so `watch_check()` can count chances in later independent games and the coach
  can eventually say "you stopped falling for it." **Without this the door is
  naming a weakness, not teaching it** (Mohit, 17 Dec).
- The coach's sentence naming that trap, written by the LLM in English, with
  the trap name, the square and the count supplied by the data — never by the
  LLM (standing rule).
- A board check on that sentence before it ships, the same gate every other
  coaching line passes.
- The door line appears only when there is a trap to name. No empty state.
- Zero change to the 79 files that mention `/play-with-coach` — the route keeps
  its address.

## 4. Explicitly out of scope (V1)

- **Endgame lessons in the new room.** 6 lessons exist and the old page can
  reach them. Measured (6.2): only 2 of the 6 join to anything the student's
  games say — the endgame evidence and the lesson keys are different
  vocabularies. Out of V1 for that reason; the map is filed, not built.
- **Deleting `frontend/src/components/coach/`.** Coach2 imports ten of those
  components and three of the hooks. The folder stays.
- **Deleting coach2's own old-screen path** (`unifiedExperience === false`
  inside `CoachPlay2.jsx`). Dead weight, but removing it is a separate job with
  its own risk.
- **Removing `backend/services/unified_pwc_coaching.py`** (the older decision
  module). It can only go once nothing reaches the old page; that is after V1,
  not in it.
- **A browse list of all 55 traps anywhere in the new room.** A catalogue is not
  a weakness.
- **Re-deriving `trap_fires`** for old games, or widening the trap detector.

## 5. Success criteria

- A student who has walked into a trap sees the coach name it on the door, and
  the trap named is one their own games contain. Checked per student, not in
  aggregate.
- **Every student who has anything to teach gets a line.** Measured per student
  across the 12-student cohort, not in aggregate. Six of twelve have no trap
  fire at all, so exposure-only would show them nothing; answer 3 says the coach
  finds something else their data supports. The criterion is: for each of the 12,
  either a line the data supports, or a stated reason there is none.
- **The coach does not repeat itself.** Open the door twice for the same student
  and the second visit either raises something else or refers to what was taught.
  Proved by the `coaching_topics` events written between the two visits, not by
  reading the two sentences.
- **The loop closes on a trap.** For at least one student: the trap is taught,
  practised, and then counted in a later independent game — a chance found by
  `watch_check()` and marked handled or missed. This is the criterion that
  separates teaching from naming, so it is a gate, not a target. If no student's
  later games contain a chance, that is "no chance yet", never improvement.
- **0 of the lines name a trap the board does not support.** This is a gate, not
  a target: one wrong line fails the release.
- Every student reaches Play with Coach after the route change — measured as
  zero accounts redirected away from `/play-with-coach`.
- Of students offered the trap line, at least a quarter open it within two
  weeks. Below that, the line is in the wrong place, not the wrong idea.
- The old page serves 0 sessions in the week after deletion.

## 6. Open questions

**6.1 The trap-pick rule has data for half the students. — ANSWERED by Mohit,
16 Dec. Not with a fallback ladder.**

- **The measurement that raised it:** on the 12-student cohort copy, non-empty
  `trap_fires` in **11 of 466** analysed games; **6 of 12** students have any at
  all; the most any one has is 4 fires across 3 games; and **none of S04, S10 or
  S12** — the three demo students — has a single one. Exposure-only would show
  nothing on Mohit's own demo accounts.
- **Mohit's answer:** *"I would need AI to adapt it randomly and store it what is
  taught and learnt, you know??"* He declined all three options offered. The
  door is not a precedence rule at all: the coach chooses from the candidates
  the data supports, varies what it raises, and both the teaching and the signs
  of learning are stored — see decision 3 and section 3.
- **What that closes:** the "silent for six of twelve" problem, because a trap
  fire is now one candidate among several rather than the only key.
- **What it leaves open, and I would rather ask than assume:** "randomly" is read
  here as *do not repeat yourself*, driven by what the memory says was already
  taught — not as a coin flip over lessons the data does not support. If Mohit
  meant literal randomness among equally-supported candidates, say so and the
  variation becomes a shuffle over that set; the store and the candidate set are
  unchanged either way. **Not blocking** — both readings build the same two
  pieces, and only the tie-break differs.

**6.2 Do students' games point at an endgame lesson? — MEASURED, answer: 2 of 6.**

- **Measured on the cohort copy, 16 Dec:** endgame evidence exists and is
  plentiful — `rook_endgame_activity` for all 12 students, `END_PASSED_PAWN`
  for 11, `END_KING_ACTIVE` for 11, plus ~12 `golden_endgame_teaching_*` ids
  across 9-11 students each. But of the **6 lesson keys**, only two have any
  matching understanding rows: `opposition` (21) and `rule_of_square` (6).
  `queen_checkmate`, `rook_checkmate`, `lucena_position` and
  `philidor_position` have **zero** in both `user_concept_understanding` and
  `concept_observations`.
- **So:** this is the four-vocabularies problem again. The endgame evidence and
  the endgame lessons are in different vocabularies with no map between them.
  Two of six join by luck of naming.
- **Decision for V1:** endgames stay out (section 4). The smallest change that
  would bring them in is a map from the endgame concept ids to the 6 lesson
  keys — not a new store, not a new detector. Filed, not built.
- **Still open:** whether 2 of 6 is worth shipping on its own. My read is no —
  two lessons is a thin door, and a map is cheap.

**6.3 Does any student still need the old page?**

- **Question:** does anything reach `/play-with-coach` expecting the old screen
  specifically — a script, an email link, a saved session?
- **Why unresolved:** 34 backend files mention the route; I have read that they
  mention it, not what each expects.
- **Unblocking step:** read the 34, before the delete commit, not before the
  route commit.

## 7. Pre-code requirements

- [x] Section 0 audit done and the overlap named.
- [x] Trap vocabulary joins: 6 of 6 observed trap names resolve to a library
      `practice_key`.
- [x] The teaching engine already accepts `trap_key`
      (`routes/coach_play.py:3149-3163`).
- [x] **6.1 answered by Mohit, 16 Dec** — the AI chooses from the supported
      candidates, varies what it raises, and the teaching and the learning are
      stored. Decision 3.
- [x] 6.2 measured, so endgames are either in V1 or out of it for a stated
      reason — measured 2 of 6, endgames out, map filed.
- [x] **The store exists and takes this without a new collection** — verified in
      `backend/services/coaching_relationship.py`: `coaching_topics` (`:46`),
      the `LEARNING_EVENTS` ladder (`:91`), `pwc_started()` (`:1065`),
      `pwc_completions()` (`:1092`), `read_topics()` (`:741`),
      `knows_idea()` (`:541`).
- [ ] The local proof stack up on the cohort copy, so the door can be shown on a
      real student's data before anyone sees it.
- [ ] **Mohit's explicit sign-off on this document.**
