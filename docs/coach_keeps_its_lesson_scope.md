# The coach keeps its lesson

Status: SIGNED by Mohit, 23 Dec 2026 ("go ahead"). Q2 and Q3 are still open; code
waits on the other section 7 items.
Asked by Mohit, 23 Dec 2026: "AI should have good reasoning and should not forget,
it shouldn't happen that AI decided to teach this today and then forgets ... a very
very intelligent AI with deterministic logic."

## 0. What already exists (audit, done 23 Dec on origin/working-code c7a3bfec4)

Most of the memory is already built. The coach forgets because of a few
specific rules, not because nothing is stored.

What exists:

| Piece | Where | What it does today |
|---|---|---|
| Objectives (the coach's "what we are working on") | `coaching_topics` docs, fields `objective_words` + `objective_plan`; `services/coaching_objective.py` (9C, signed 17 Dec) | Up to five, one per strand. Status comes from events: suspected, seen or dropped. |
| The lead (the ONE thing on Home) | `objective_lead` events; `choose_lead` (`coaching_objective.py:839-929`) | A lead named less than 7 days ago stays (`LEAD_HOLD`, `:667`), but only while it still has a built activity. |
| Rules that end an objective | `answer_voted` (`:1406`), `games_voted` (`:1448`), the objective's own `decide` (`:1053`) | Right or wrong answers, and the watchlist's verdict on later games, confirm or drop it. |
| The AI letter | `services/coach_reading.py` | Reads about ten games plus past answers (`coach_game_pack.py:713-719`). Its lesson becomes a suspected `need:` objective (`lead_from_reading`, `:1026`). |
| Day card | `services/daily_plan.py` `objective_task` | The lead's step. Untouched steps are picked again on every open. |
| Week plan | `services/player_plan_week.py` | Its own step and its own weekly verdict. |

Why it forgets (checked in the code):

1. **A lesson with no exercise loses the lead.** `choose_lead` keeps a lead only
   while `activity_of` gives it an exercise (`:920-922`). The letter's lesson has one
   exercise, the letter's position. Once it is answered there is no exercise left,
   so the lead goes back to the code picker. `coach_reading.py:976-980` says this
   itself.
2. **A confirmed letter lesson has nothing to teach with.** A "seen" objective needs
   a lesson idea or a Develop kind (`_built_activity`, `:725-768`). A `need:` topic has
   neither, so even a confirmed lesson cannot lead.
3. **The AI is not told what it decided before.** The letter's input has the games
   and past answers, but not the current lesson, when it began, or how the student
   has done on it since (`coach_game_pack.py`, no objective is read).
4. **Pages pick separately.** The week plan picks its own step, so it can differ
   from the focus card (known bug).

A correction to what I told Mohit earlier in chat: nothing in the live app writes a
new letter after a new game. `needs_reading` exists, but only hand-run scripts call
`write_reading` (`scripts/store_one_reading.py`, `try_one_reading.py`). So the letter
does not change daily. The lesson gets lost through point 1, not through rewrites.

**Decision: EXTEND.** No new store, no new engine. Change the rules above, so one
lesson stays until a rule says it is finished, and give the AI its own history.

## 1. What it is

The coach picks one lesson for a student and keeps it. It keeps it across days,
pages and letters, until the student's own answers and games show it is learned,
or show it was the wrong lesson. The reasoning (why this lesson, what we saw in the
games) comes from the AI. The memory, and the rule for when a lesson ends, are
plain code that the AI cannot skip. Every time the AI writes, it first reads what
it decided before and how the student has done since, and it must say whether to
keep the lesson, finish it or change it. A change needs proof from the games,
which code checks.

## 2. What the student sees

Home, top card (desktop and phone, same words):

```
+------------------------------------------------------------+
|  WHAT WE ARE WORKING ON              started Mon 20 Dec    |
|                                                            |
|  Before you attack, look at their checks and captures.     |
|                                                            |
|  Why: in 3 of your last 10 games you went for an attack    |
|  and missed a check that turned it around.                 |
|                                                            |
|  So far: 2 of 3 positions right on your own.               |
|          1 game since, and you kept it once.               |
|                                                            |
|  We finish this when you get it right on your own and      |
|  keep it in your games.                                    |
+------------------------------------------------------------+
|  TODAY                                                     |
|  1. A position from your game vs. (opponent), move 22.     |
|     Same lesson, a new position.                           |
|  2. Play a game. Before each attack, look at their checks. |
+------------------------------------------------------------+
```

(Player text follows the house rule: no numbers except ratings. The counts above
are there to show the idea and will become words, for example "most positions right
so far".)

The letter, when the coach writes again:

```
Last week we started on looking at their checks before you attack.
In your games since, you did it twice and missed it once, against
(opponent). That one cost you the game. So we keep going with it this
week, with new positions from that game.
```

When a lesson ends, Home says so once, for example "Done: you keep checking
their replies now. Next we work on ...". It never swaps without saying why.

## 3. In scope (V1)

- **Keep rule.** The lead stays until an end rule fires. Running out of exercises
  no longer ends it.
- **Next exercise for the same lesson.** When the exercises run out, code finds
  the next one for the same lesson, in this order:
  1. more positions from the student's own games that match the lesson (by
     detector key or by the positions the letter named);
  2. the matching theme drill (puzzles);
  3. a Develop row (for example "what will they play?");
  4. a coach game from one of those positions.
  If none can be built, Home still shows the lesson, with a play step that names
  it. It never swaps it quietly.
- **End rules, written when the lesson starts and shown to the student.** There are
  three ways a lesson ends:
  - done: right on his own plus kept in games;
  - dropped: the evidence says it was the wrong lesson;
  - replaced: only by a bigger problem that code has proven.
  These build on the existing `decide`, votes and watchlist verdicts. The exact
  counts are an open question (Q1).
- **The AI reads its own history.** The letter's input gets the current lesson, its
  start date, the evidence it began with, and the answers and game moments since.
  The AI must return one of keep, finish or change, with game references. Code
  checks those references (the existing `check_facts`). Only an end rule can end the
  lesson. A "change" from the AI is a proposal that code checks against those rules.
- **Every AI writer reads the same memory.** Both lesson writers (the letter,
  `coach_reading`, and the reading of his history and explanations,
  `objective_reading`) read the current lesson before proposing. A new letter
  cannot replace it; the reading's suspected concerns are kept as memory behind
  it and never lead. Replacing a lesson is only for the end rules (Q4).
- **One lesson everywhere.** The focus card, the day card's lead step, the week
  plan's step, the letter and the coach-game practice all read the same lead. The
  week plan shows the lead's lesson and its verdict, not a second pick.
- **A lesson log.** A dated history of each lesson (started, exercises, answers,
  games, ended and why), built from the events already on `coaching_topics`. It
  shows on Progress, and the coach and the AI read it.
- The keep rule, next-exercise rule and one-lesson rule apply to every student,
  because they are code. The letter part applies where a letter exists.

**What ends a lesson in V1, as built (piece 1, coordinator 23 Dec).** Until the
fallback exercise (Q3) and the end rules (Q1/Q4) exist, a lesson ends when:
- it is dropped (a right answer on its own, or the watchlist calls it resolved), or
- it has no exercise left (`activity_of` gives none). One wrong answer confirms the
  letter's lesson and leaves it no exercise, so today this ends it on the same
  day, as before. This is the forgetting the scope exists to fix, and it stays
  until Q3 lands.
While a lesson has an exercise, a new letter cannot replace it.

## 4. Explicitly out of scope (V1)

- **A new store or collection.** Everything lives on `coaching_topics` and its events.
- **The AI deciding chess facts.** The engine and detectors give the facts; the AI
  writes English and reasoning only (constitution section 4).
- **Writing letters automatically for every student.** When the AI writes again is
  Q2. V1 keeps the hand-run script, plus a rewrite when the student has played
  enough new games, only if Mohit picks that in Q2.
- **A coach (academy) overriding the lesson.** It is wanted later; it needs the
  academy screens first.
- **Changing the page layout.** The 7 boxes and the rating score stay as they are
  here; that belongs to `page_becomes_conversation`.
- **New detectors.** V1 uses the ones the lead already uses.

## 5. Success criteria

- **No silent swaps.** On prod, over two weeks, every change of a student's lead
  has a recorded reason (done, dropped or replaced). Measured from `objective_lead`
  and `objective_*` events. Target: zero changes without a reason. The baseline
  must be measured first (section 7).
- **The lesson is still there a week later.** Of the leads started, the share still
  leading 7 days later unless an end rule fired. Target: all of them.
- **It changes play.** On the lesson's own topic, the watchlist verdict in the
  student's games after the lesson against before (`coaching_relationship.judge`).
  We report it, with the honest caveat that two weeks is short (we state the
  smallest effect we could detect, per our own rule).
- **Mohit's own judgment** after two weeks on his account: does the coach seem to
  remember and reason? This is a yes or no, plus what felt wrong.

## 6. Open questions

1. **What counts as "done"?** How many right answers on his own, and how many games
   where he kept it?
   - Why it is open: there is no data cut yet.
   - Next step: `/lock-via-data` on past answers and watchlist verdicts.
2. **When does the AI write again?** By hand, after N new games, or weekly?
   - Why it is open: this is Mohit's choice; each letter costs one model call.
   - Next step: Mohit picks.
3. **What if no exercise can be built for a lesson?** Is a play step that names the
   lesson enough, or should the AI pick a different lesson that has exercises?
   - Why it is open: product choice.
   - Next step: Mohit picks; the recommendation is to keep the lesson.
4. **What counts as "a bigger problem" that may replace a lesson?**
   - Why it is open: it needs a rule that code can check, such as the watchlist
     calling another topic "repeated" in recent games.
   - Next step: data from the same lock as Q1.
5. **Does the week plan keep its own verdict words, or use the lesson log?**
   - Why it is open: there are two ways to say the same thing.
   - Next step: decide during the pre-code audit.

## 7. Pre-code requirements

- Mohit signs this document. DONE, 23 Dec.
- **Baseline:** how often leads change today, and with what reason, on prod. This
  is a read of live data, so it needs Mohit's OK for that run.
  - DONE for Mohit's account, 23 Dec (his OK; read only;
    chessguru_tasks/COACH_KEEPS_LESSON/baseline/read_run1.log):
    - Day cards before 21 Dec never stored which step led (22 of 25 days have no
      lead flag), so what Home led with then cannot be counted.
    - The 3 days with a flag led with 3 different steps: a calculation practice
      (21 Dec), a "what will they play?" practice (22 Dec), and the letter's lesson
      (23 Dec). The first two are the same rule changing the practice after his
      explanation; the read does not show whether the topic changed.
    - On 23 Dec, 95 minutes after the letter's lesson was saved, a second AI writer
      (`objective_reading`, also proposer `ai_reading`) wrote a suspected
      `piece_safety` concern, without reading the letter's lesson. It dropped later
      that day. CORRECTED 23 Dec: that concern was never a competing lesson. It has
      no lead flag, so it could not lead, and a detector topic gives the day card's
      picker nothing (`daily_plan.py:2386-2388`), so he never saw it. What COULD
      replace the lesson was a second letter: its lesson is a proposer's lead too,
      and once the week's hold ran out it took the lead (local replay, day 7). V1
      stops that and keeps the reading's concerns as memory "behind" the lesson
      (branch coach-keeps-its-lesson, 3743ebde6).
  - All students: not run. It needs Mohit's OK for that run.
- Q1 and Q4 thresholds locked with `/lock-via-data`.
- Q2 and Q3 answered by Mohit.
- A list of which exercise builders exist for each kind of lesson. Most exist:
  theme drills, Develop rows, coach games from a position. The "more positions
  from his games for a `need:` lesson" builder is the main new piece.
- The coordinator assigns the lane and the release.
- `/audit-pre-code` passes before the first file.
