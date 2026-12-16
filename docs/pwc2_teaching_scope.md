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
