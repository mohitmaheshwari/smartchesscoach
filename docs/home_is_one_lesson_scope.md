# Home is one lesson

Status: DRAFT, waiting for Mohit's sign-off. No code until he signs.
Asked by Mohit, 24 Dec 2026 (typed in the coordinator's window): "i still don't
think home-dashboard is giving us what we want, coach doesn't give you so much to
do, you know, there are lot of different exercises that you're doing, how are you
improving??"

This scope folds in two earlier pieces:
- `page_becomes_conversation` (chessguru_tasks/HOME_DASHBOARD_AI_TRACE, 22 Dec):
  the coach's talk goes on the page instead of being thrown away.
- `docs/coach_keeps_its_lesson_scope.md` (signed 23 Dec): the coach keeps one
  lesson until a code rule ends it. Piece 1 of it (3743ebde6 + faeb098af) is
  accepted for the next release and is not changed here.

## 0. Feasibility first (audit on origin/working-code c7a3bfec4, code read only)

No live data was read for this section. One check was run on my own machine,
on a position I already had: the letter's position (game 8, move 22), with a
local Stockfish.

### 0.1 Can today's lesson be measured in his games?

Today's lesson, from the letter: "Before launching an attack, look for the
opponent's forcing checks and captures."

**Answer: not as worded.** Three reasons:

1. **No detector knows when he is "launching an attack".** Nothing in the
   detector registry (`services/detector_quality.py`) marks a move as the start
   of an attack.
2. **"Look for" is a thought.** We only see the move. A code check can say
   whether the move left something unanswered. It cannot say what he looked at.
3. **The nearest trusted detector counts misses only.**
   - `gap:king_safety:ignored_king_attack` is Plan grade
     (`detector_quality.py:542-593`). It fires when the opponent presses near
     his king, his move does not defend, and it costs a lot
     (`cognitive_gap_subtypes.py:410-475`).
   - On the letter's own move (f4) it fires. Checked on my machine: Stockfish
     depth 22 gives about ten pawns lost, and
     `classify_king_safety` returns `ignored_king_attack`. This used my local
     engine, not the stored analysis. Whether the stored row says the same is
     not checked (that needs a live read).
   - But there is no "he did it" side for the king. The code says so itself:
     king safety "has no chance field until a king-only one exists"
     (`coaching_relationship.py:381-383`). So Home could show his misses, but
     never a game where he got it right.
   - `allowed_mate_exact` (Caption grade, `:594`) does not fire on f4: an
     exhaustive search finds no forced mate within four moves after f4 (local
     check with `services/forced_mate.py`).

**What can be measured both ways today.** These topics already have a "did it"
and a "missed it" field, read from stored board checks
(`coaching_relationship.chance_outcome`, `:372-417`):

| Topic | What counts as "did it" / "missed it" | Trust |
|---|---|---|
| `piece_safety` | the piece he moved can or cannot be won (`destination_safety_exact`) | Plan grade (`detector_quality.py:1070`) |
| `opponent_threats` | their last move attacked something of his (a bigger piece, a loose piece, two at once, or a mate in one); his move answered it or did not (`move_observation_deriver.py:385-402`, `:1351-1355`) | Board rule, used by the watchlist today. **No promotion packet**: not graded in `detector_quality.py` |
| `missed_tactic`, `fork`, `skewer`, `free_material` | a proved chance was there; he took it or not | miss labels Plan grade; the chance counts are Shadow |
| `time_management` | the clock habit, once per game | Plan grade |

**How to word the lesson so it can be measured.** Two options:

- **Option B (recommended): "After each move they make, ask: what does it
  attack? Answer that before your own plan."** This keeps the letter's meaning
  ("choose your own threat before checking what they threaten") and maps to
  `opponent_threats`, which has both sides. The catch: that field has no
  reviewed packet. Before the coach tells him "you did it", Mohit hand-checks a
  sample of its calls (section 7).
- **Option A: keep the king wording**, "When their pieces gather near your king,
  deal with that before your own attack." Misses come from the Plan-grade king
  detector. The "did it" side needs a new king chance field, validated before
  use. Until then Home can only show misses. That breaks part 2 of this scope,
  so A is a later step, not V1.

The rule this gives (for every student, not only this lesson): **a lesson may
lead Home only if one two-sided field can count it in his games.** The letter
must pick its lesson from that list. This also applies the house rule that the
model writes English, never chess.

Not checked: whether game 8 move 22 is itself an `opponent_threats` chance
(Black's previous move is not in the files I hold). If it is not, the letter's
position stays as the opening example, and the lesson's exercises come from
the chances in his games.

### 0.2 What already records "did it" and "missed it"

All of this exists today. No new store is needed.

| What | Where | What it records |
|---|---|---|
| A chance per move | `coaching_relationship.chances` (`:491-524`) | each move where the topic came up: handled or missed, with the board (`fen_before`, the move, the move number; `:554-566`) |
| The verdict over games | `judge` (`:581-625`) | no_chance / applied / repeated / mixed / improving / resolved, plus the latest handled and the latest missed chance, each with its board (`:602-603`) |
| Events on the topic | `events_for_verdict` (`:628-640`) | reassessed, applied, repeated, reopened, improving, resolved, written on `coaching_topics` |
| A "resolved" rule | `:55-70` | 5 handled, over 3 games, the last 3 clean. The code calls these "starting picks, not measured" |
| The talk opens on new evidence | `next_conversation` (`:768-792`) | after new games: a good move on the watched topic first, then a miss, each with its board. This is on My Coach; `/home-dashboard` throws it away (`home_dashboard.py:38-41`) |
| Answer memory, six states | `answer_memory.py:793-810` | no evidence, done alone, with help, struggling, slipped, used in games |
| "Done alone" | `curriculum_map.py:48` | 3 fresh right answers without help |
| "Used in games" | `answer_memory.found_in_games` (`:883-905`) | the same chance field, in his rated games after he learned it; at least 2 found |
| Objective events | `coaching_objective.py`; events list at `coaching_relationship.py:100-116` | suspected, seen, dropped, lead; learning events: introduced, practised with help, shown alone, recalled, applied in game |

So "did he do it in this game, show me the board" already exists for every
topic in the 0.1 table. It is built for My Coach's talk and for the watchlist
line. Home never shows it. The king topic is the gap.

### 0.3 What Home shows today (`frontend/src/pages/HomeDashboard.jsx:619-662`)

1. Rating card: rating, goal, "to go"
2. Coach card: headline, the letter's board and question, the letter (folded)
3. Today's session: the day plan's rows (on 23 Dec for Mohit: six rows, six kinds)
4. Our current focus: title and a status tag ("Checking")
5. Ask your coach
6. Before your next game: clock advice
7. Watch a game with your coach
8. Learning plan (folded): the watchlist

Only the focus row in Today serves the focus. Nothing says whether the focus is
working.

**Decision: EXTEND.** Same page (`/home-dashboard`), same stores. `/home` is not
touched. The page is cut down to one lesson. Its parts move under one "More"
link.

## 1. What it is

Home becomes one lesson and one coach. At the top, the coach speaks: what we are
working on, and why, from his own games. Below it, today has at most two things,
both on that lesson: one position from his own games, and his next game, played
with the lesson in mind. After each new game, the coach says in plain words
whether he did the lesson's thing in that game. The coach shows the board of one
time he did it and one time he missed it. Code decides those, not the AI. When
code says the lesson is learned, the coach says so once, and the next lesson
begins. Everything else on today's page moves behind one "More" link.

## 2. What the student sees

Player text follows the house rules: simple English, no numbers except ratings.
The mocks use Option B's wording. "(name)" and "(opponent)" stand in for real
names.

### Desktop

```
+--------------------------------------------------------------------------+
|  Good evening, (name)                                         More  v    |
+--------------------------------------------------------------------------+
|  YOUR COACH                                                              |
|                                                                          |
|  You spot attacking chances and keep making threats. I think that pulls  |
|  your eyes away from what their last move is doing. So this is what we   |
|  work on now:                                                            |
|                                                                          |
|     After each move they make, ask: what does it attack?                 |
|     Answer that before your own plan.                                    |
|                                                                          |
|  Read my whole letter  >                               Started Tuesday   |
+------------------------------------+-------------------------------------+
|  TODAY: two things, both on this   |  HOW IT IS GOING                    |
|                                    |                                     |
|  1. A position from your game      |  Your game yesterday, (opponent)    |
|     against (opponent).            |                                     |
|     Their last move attacks        |  [board]  You did it.               |
|     something. Find it, then       |  Their bishop went after your       |
|     play your move.                |  knight, and you moved it first.    |
|     [ Start ]                      |                                     |
|                                    |  [board]  You missed it.            |
|  2. Your next game.                |  Their rook hit your loose bishop.  |
|     Before each move, ask what     |  You went on with your attack and   |
|     their last move attacks.       |  lost the bishop.                   |
|     [ Play on Lichess ] [ Play me ]|                                     |
|                                    |  So far: kept in one game, missed   |
|                                    |  in one. We keep going.             |
+------------------------------------+-------------------------------------+
|  Reply to your coach  [ type here ...                         ] [ Send ] |
+--------------------------------------------------------------------------+
```

### Phone

```
+--------------------------------+
| Good evening, (name)   More v  |
+--------------------------------+
| YOUR COACH                     |
| You spot attacking chances and |
| keep making threats. I think   |
| that pulls your eyes away from |
| what their last move is doing. |
|                                |
|  After each move they make,    |
|  ask: what does it attack?     |
|  Answer that first.            |
|                                |
| Read my whole letter  >        |
+--------------------------------+
| TODAY                          |
| 1. A position from your game   |
|    against (opponent).         |
|    [ Start ]                   |
| 2. Your next game, with this   |
|    in mind.                    |
|    [ Play ]                    |
+--------------------------------+
| HOW IT IS GOING                |
| Your game yesterday            |
| [  board  ]                    |
| You did it. Their bishop went  |
| after your knight, and you     |
| moved it first.                |
| [  board  ]                    |
| You missed it. Their rook hit  |
| your loose bishop.             |
| So far: kept once, missed once.|
+--------------------------------+
| Reply to your coach [_____] >  |
+--------------------------------+
```

### Other states (same place on the page)

- **A game with no chance for the lesson:** "Your game yesterday did not give a
  chance to use this. That says nothing yet, good or bad."
- **Nothing played since the lesson began:** "How it is going" shows the
  position he answered, and "Your next game will show it."
- **Lesson learned:** "Done. In your last few games you answered their threats
  every time, and you found it alone in the positions. Next we work on: (next
  lesson)." Said once, then the next lesson takes the top.
- **No position left for item 1:** only item 2 shows. The lesson stays (this is
  the scope's answer to Q3 of the earlier doc).

### What goes where

| Today on Home | In this scope |
|---|---|
| Coach card + letter | Stays at the top, open. The letter's talk is the coach's opening words (page_becomes_conversation steps 1-2) |
| Our current focus + "Checking" tag | Merged into the coach card (the lesson line). The tag goes; "How it is going" replaces it |
| Today's session (six rows) | Two rows, both on the lesson. The other rows go to More > Other practice |
| Ask your coach | Becomes "Reply to your coach" under the coach, in the same thread (page_becomes_conversation step 4) |
| Before your next game (clock) | Folded into item 2's words when there is clock advice |
| Rating card | More > Progress (open question Q8) |
| Watch a game with your coach | More |
| Learning plan / watchlist | More > What else I am watching |

## 3. In scope (V1)

- **The lesson rule.** A lesson may lead Home only if one two-sided field from
  the 0.1 table counts it. The letter's lesson must name one of those topics,
  or it is not stored as the lead.
- **The coach card.** It shows the lead lesson in the coach's words. The letter
  stays open and readable. The talk is no longer thrown away on this page; it
  is recorded as shown once (`home_presented`, surface `home_dashboard`).
- **Today: at most two rows, both on the lesson.**
  1. A position from his own games where the lesson's chance came up (from
     `chances`), missed ones first, newest first, never one he already
     answered. Judged by the engine (Watch's `judge_try`) and by the field's
     own board check. His answer goes to answer memory (`record_answer`), as
     today.
  2. His next game, with the lesson in words. It ticks when a new game of his
     is analysed. "Play me" opens a coach game from one of the lesson's
     positions, when there is one.
  If no position is left, only row 2 shows. The lesson does not change.
- **How it is going.** After each new analysed game of his:
  - code runs the lesson's field over that game (`chances` + `judge`);
  - it picks one handled and one missed chance, each with its board, from that
    game; if that game has only one kind, the other comes from earlier games
    since the lesson began;
  - the words come from fixed sentences filled with code facts (no model call);
  - a game with no chance says so, and is never counted as progress.
- **The end of a lesson.** Code decides, from rules built on what exists:
  - learned: the `judge` verdict "resolved" on his games AND "done alone" on
    the positions (exact counts: Q1);
  - dropped: the evidence says it was the wrong lesson (rule: Q1/Q4);
  - replaced: only by a bigger problem that code has proven (Q4).
  When it ends, the coach says so once, with the reason. The next lesson starts
  the same day.
- **More.** One link holds: Progress (rating and goal), Watch a game with your
  coach, What else I am watching, Other practice (the day plan's other rows).
  Nothing is deleted; it is only moved off the first screen.
- **The coach-keeps-its-lesson rules apply.** One lesson everywhere; a new
  letter cannot replace it; a lesson ends only by a rule.

## 4. Explicitly out of scope (V1)

- **A new store or collection.** Everything uses `coaching_topics`, its events,
  answer memory and `move_observations`.
- **The AI deciding "did it" or "missed it", or when a lesson is learned.** The
  AI writes the letter only.
- **A king "did it" field (Option A).** It needs a new chance field and its own
  validation first.
- **Promoting `opponent_threats` to a grade.** V1 needs Mohit's hand check
  (section 7), not a full promotion packet.
- **Changing `/home`.** That needs Mohit's own OK.
- **Redesigning Progress, My Coach or the training pages.** They only receive
  links.
- **An academy coach choosing the lesson.** Wanted later.
- **Writing letters automatically for every student.** When the AI writes
  again is Q2.

## 5. Success criteria

- **It changes play.** On each student's lesson field: the share of chances
  handled in his rated games after the lesson began, against before it, on the
  same field. Reported with the number of chances and the smallest change we
  could detect (house rule: a null needs its power).
- **Lessons end by a rule.** Of the lessons started, the share that end
  learned, dropped or replaced, each with a recorded reason. Target: no lesson
  changes without a reason.
- **The student does the two things.** The share of days on which row 1 is
  done, and the share of new games that come after a day with the lesson
  shown.
- **Mohit's judgment** after two weeks on his own account. He answers yes or no
  to two questions: "Do I know what I am working on?" and "Do I know if it is
  working?" He also says what felt wrong.

## 6. Open questions

1. **What counts as "learned"?** Is it the `judge` "resolved" rule (5 handled, 3
   games, last 3 clean) plus "done alone" (3 fresh right), or other counts?
   - Why open: those numbers are starting picks, never measured.
   - Next step: `/lock-via-data` on past chances and answers. That needs a live
     read and Mohit's yes.
2. **When does the AI write a new letter?**
   - Why open: Mohit's choice; each letter costs model calls.
   - Recommendation: when a lesson ends, plus by hand.
   - Next step: Mohit picks.
3. **No position left for row 1: keep the lesson with only the play row?**
   - Why open: Mohit was asked on 23 Dec and has not answered.
   - Recommendation: yes, keep it.
4. **What counts as "a bigger problem" that may replace a lesson?**
   - Why open: it needs a rule code can check.
   - Next step: the same data lock as Q1.
5. **Option B or Option A for today's lesson wording?**
   - Why open: product choice.
   - Recommendation: B now, and A later, once a king "did it" field is validated.
6. **Is `opponent_threats` right often enough to tell a student "you did it"?**
   - Why open: it has no reviewed packet.
   - Next step (coordinator, 24 Dec: do not make Mohit QA): I check about 50
     of its calls from real games myself, handled and missed, with
     python-chess and the engine, using the same packet method as the
     detector promotions. Each call gets a ruling: true, false or unsure,
     with the board reason. Then Mohit rules on 10 of them, the hardest ones,
     which I pick.
7. **Does the Reply box stay on Home, or only on My Coach?**
   - Why open: product choice.
   - Recommendation: keep it, as the reply line under the coach.
8. **Does the rating leave Home?**
   - Why open: Mohit cares about the rating (the 905 report), so moving it is
     his call.
   - Recommendation: a one-line rating in the header, with the full card
     under More.

## 7. Pre-code requirements

- Mohit signs this document.
- Q2, Q3, Q5, Q7 and Q8 answered by Mohit (the coordinator put them to him on
  24 Dec, with the recommendations). No live read and no code before that.
- Live reads, each with Mohit's fresh yes in my window:
  - Is game 8 move 22 an `opponent_threats` chance? Which detector key does the
    stored row carry?
  - No other live read. CHANGED 24 Dec: how often the chances come, and the
    Q6 sample, come from the local 11-student copy instead, so they need no
    live read. Measured there with today's rule: 3,776 judged threat chances,
    about eight or nine a game for every student, missed share 5.0% to 11.0%
    (chessguru_tasks/COACHING_INTELLIGENCE/logs/run3_two_sided_counts_fixed.log;
    an earlier run1 count was wrong, see the first-response correction).
- Q1 and Q4 locked with `/lock-via-data`.
- The Q6 packet: my rulings on about 50 calls, then Mohit's rulings on the 10
  hardest. If too many calls are wrong, Option B waits too, and the lesson rule
  picks from `piece_safety` and the other Plan-grade topics.
- coach-keeps-its-lesson piece 1 is released.
- The coordinator assigns the lane and the release.
- `/audit-pre-code` passes before the first file.
