# Opening and trap teaching inside Play with Coach 2 — scope

Asked by Mohit, 16 Dec 2026: *"I like play-with-coach2 much more than
play-with-coach, but I want the opening and trap teaching and all but adaptive
to what player really knows there, can we build that in coach2 and remove
coach1 entirely where it is referenced."*

Read at `working-code` 673ce7b6a. Re-checked against 5a41668cc (Release 146):
`git diff --stat` over every file named here printed nothing, so R146 changes
none of it.

Status: **Section 0 only. Sections 1-7 are not written yet, and no code starts,
until Mohit has seen this audit and picked a path.**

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

Sections 1-7 are written against those two answers. Section 6 carries one
measured challenge to answer 2 — see 6.1 before signing off.

---

## 1. What it is

Today a student opens Play with Coach and gets the old screen. The coach can
warn them mid-game that a trap is coming, but there is no way to say "teach me
this". The 55 trap lessons and 6 endgame lessons that exist can only be reached
from a browse list on the old page.

After this change there is one Play with Coach — the new room — and the coach
opens it by naming the one trap this student has actually fallen into, in its
own words, from their own games. Not a list of 55. One thing, because the
student's games point at it.

The opening side already works this way. This gives traps the same treatment
and makes the new room the only room.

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

For a student with no trap in their games, the third line is simply not there.
No "you have no traps" message, no empty state, no padded list. The door stays
as it is today.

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
- **0 of the lines name a trap the board does not support.** This is a gate, not
  a target: one wrong line fails the release.
- Every student reaches Play with Coach after the route change — measured as
  zero accounts redirected away from `/play-with-coach`.
- Of students offered the trap line, at least a quarter open it within two
  weeks. Below that, the line is in the wrong place, not the wrong idea.
- The old page serves 0 sessions in the week after deletion.

## 6. Open questions

**6.1 The trap-pick rule has data for half the students. (Blocking.)**

- **Question:** should the door fall back to the traps that live in the openings
  the student actually plays, when they have walked into none?
- **Why unresolved:** Mohit chose "traps they walked into". Measured on the
  12-student cohort copy, that rule is silent for half of them:
  non-empty `trap_fires` in **11 of 466** analysed games; **6 of 12** students
  have any at all; the most any one has is 4 fires across 3 games; and **none of
  S04, S10 or S12** — the three demo students — has a single one. So on his own
  demo accounts this door would never appear.
- **Unblocking step:** Mohit's call at sign-off. Exposure-first with the opening
  fallback second is my recommendation; exposure-only is a smaller, honester V1
  that shows nothing to six of twelve students.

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
- [ ] **6.1 answered by Mohit** — the pick rule is the product here.
- [ ] 6.2 measured, so endgames are either in V1 or out of it for a stated
      reason.
- [ ] The local proof stack up on the cohort copy, so the door can be shown on a
      real student's data before anyone sees it.
- [ ] **Mohit's explicit sign-off on this document.**
