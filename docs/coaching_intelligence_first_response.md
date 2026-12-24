# Coaching intelligence brief: first response

Answer to section 30 of Mohit's brief of 24 Dec (chessguru_tasks/COACHING_INTELLIGENCE_BRIEF.md).
Scope only. Nothing is built, deployed or spent.

How to read this:
- Code references are to `release-174` (a2272cd9b) unless a line says otherwise.
- **[checked]** means I read the code or ran a local script this session.
- **[not checked]** means I did not, and the line says what would settle it.
- **[GR]** means Game Review read it at that line today. I did not re-read it.
- The student example uses the local 11-student copy (pulled 15 Dec; S08 is S01, so S08 is left out).
  No names, usernames, game links or dates appear here. Local scripts and logs:
  chessguru_tasks/COACHING_INTELLIGENCE/ (they stay on this PC).
- No live data was read. No model was called.

## 1. Product understanding

Today ChessGuru shows a student many things the system can do: a focus, a list of exercises
of different kinds, a chat and a game to study. The brief asks for one coach. It understands the
student, holds one direction, teaches new things as well as fixing old ones, and shows the
student whether the work is changing their games.

The difference is not warmer words. There are three real differences:
1. **Who decides.** Today code rules pick the focus and the exercises. In the brief, an AI reads
   the person and proposes what matters, and code checks every chess fact and grades every answer.
2. **One direction everywhere.** Today Home, the day plan and the week plan can each name a
   different thing (section 3, rows 7 and 8).
3. **Proof of learning.** Today the page counts activity. The brief separates "done with help",
   "done alone", "remembered" and "used in a real game", and uses that to decide the next step.

## 2. Where I agree, disagree, or think something better already exists

**Agree:** the engine owns the facts, the AI owns understanding and judgement, one direction,
no new stores, AI runs on events and not on page loads (brief sections 4, 20 and 21).

**Push back:**

1. **"AI is used mainly to write" is out of date.** Since 22 Dec an AI letter
   (`services/coach_reading.py`) reads about ten whole games, with the student's past answers
   from conversations (`build_student_context` reads `reflection_sessions`,
   `coaching_conversation_runtime.py:181`). Its lesson becomes the lead objective
   (`lead_from_reading`, `coach_reading.py:1026`) [checked]. What is missing is not the AI. These
   are missing:
   - nothing triggers it: `needs_reading` (`:887`) is called only by tests, and letters are
     written by hand-run scripts [checked];
   - it does not read its own past decision;
   - its lesson often has nothing to teach with once the letter's one position is answered.
     Fixed in part by coach-keeps-its-lesson, in release-174 [checked: `current_lesson`,
     `coaching_objective.py:683`].
2. **Do not add the section 8 schema as a new record.** Most of its fields already have a home:
   the stored reading (letter, moment, critic, facts), `objective_plan` (evidence, votes, decide),
   and `coaching_topics` events. Add only what is missing: `current_objective_review`
   (keep / finish / change, with references), `strengths`, `unresolved_questions`.
3. **"Prove coaching judgement" (stage 2) cannot be settled by statistics on 11 people.** The
   frozen AI_PICKS test measured this: two pickers must be 24 places apart to beat luck, the code
   scores 49, and a perfect pick scores 80 [checked: AI_PICKS/STEP1.md]. So Mohit's blind reading
   must decide, with "no false proof" as a hard gate. The brief's section 29 says the same.
4. **"A missing lesson must not hide a need" is right, but Home needs more.** Home's fifth question
   is "Am I improving?". Code can answer that only if the lesson has a field that counts both
   "did it" and "missed it" in his games. So the rule is: any need can be recorded and
   investigated, but only a countable lesson leads Home (draft scope waiting for Mohit:
   docs/home_is_one_lesson_scope.md, on branch coach-keeps-its-lesson-scope, 55e1c48f6).
5. **The threat lesson fits S01, but the numbers need care.** On the local copy, the "their last
   move attacked something" chance comes about eight or nine times a game for every student, and
   the share missed runs from 5.0% to 11.0% across the 11. S01 is the highest, at 11.0% (S03 is
   8.5%) [checked: logs/run3_two_sided_counts_fixed.log, today's rule]. With that many chances a game, the
   watchlist's "resolved" rule (5 handled, the last 3 clean, `coaching_relationship.py:66-70`,
   called "starting picks" in the code) would fire on luck. That rule must be set per field.
6. **The week-plan bug: fix it by deleting the second pick, not by tuning it.**
   `player_plan_week.decide` still keeps last week's step unless its verdict is exactly "kept"
   (`player_plan_week.py:212`) [checked]. The brief's "one direction" rule means the week plan
   should show the one lesson and its verdict. Then the bug has nothing to act on.
7. **Strengths are measured but do not steer the plan.** S01 punished 36 of 56 opponent
   mistakes on the local copy [checked: logs/run4_s01_examples_fixed.log]. GR reports 1,187 of 2,522
   opponent gifts answered with the best reply [GR, not re-checked]. The punish fields are read
   for praise and the coach file (`praise_talk.py`, `punish_rate_coaching.py`,
   `player_coach_file.py`) [checked by grep]. The letter's game pack does not read them
   (`coach_game_pack.py`), and neither does the lead choice [checked by grep]. Whether
   `build_student_context` passes them to the letter is not checked. Adding them to the
   letter's input is cheap.
8. **Before an AI ranks Watch stops, rank them by the lesson.** Watch already ranks stops by the
   student's learning state (`picker.py:295` `_memory_rank`, `:305` `teach_once`) [GR]. Ranking
   by the current objective is a small code change. An AI ranker comes after, behind the same
   chess check.
9. **Ratings.** The resolver picks one platform, with no time control
   (`rating_resolver.py:160-185`) [checked]. The brief asks for platform plus time control, and a
   teaching level that is never shown as a rating. Mohit asked for ChessGuru's own rating range after
   the 905 report. It is still his decision, and it comes first: every AI packet carries the rating.

## 3. What exists today

| # | Capability | State | Code |
|---|---|---|---|
| 1 | Engine facts, move rows, board-checked fields | Operational | `move_observation_deriver.py`; `detector_quality.py` grades (only Plan-grade ids may plan) [checked] |
| 2 | Whole-history profile, peer rates | Operational | `player_coach_file.build_file` `:1007`; reads 240 games for openings, 60 for behaviour (`:124`, `:130`) [checked] |
| 3 | AI reads whole games + past conversation answers | Partly | `coach_reading.write_reading` `:674`, facts checked by `check_facts` `:337`; run by scripts only; model `gpt-6-luna` by default (`:47`) [checked] |
| 4 | AI sorts the student's typed reason | Operational | `objective_reading.llm_explanation_code` `:200`, `claude-haiku-4-5` (`:173`) [checked] |
| 5 | Objective store, gate, lifecycle | Operational | `write_objective` `:1108` (AI may propose only "suspected"); `PROPOSERS` `:310`; `choose_lead` `:880`; 7-day hold `:667` [checked] |
| 6 | One lesson kept across letters | Partly (release-174) | `current_lesson` `:683`, `held_by_lesson` `:709` [checked]; no next exercise after the letter's position |
| 7 | Week plan follows the lesson | Missing | `player_plan_week.decide` `:205` picks its own step [checked] |
| 8 | Day plan | Operational, too wide | `daily_plan.today` `:2841`; six rows of six kinds for S01 on 23 Dec [checked, saved page] |
| 9 | Need → teaching method map | Partly | `METHOD_DEVELOP` (did_not_see → probe, miscalculated → calculation), `coaching_objective.py:324`; `STEP_IDEA` `daily_plan.py:943`. No "coverage gap" record [checked] |
| 10 | "Did it / missed it" per game, with the board | Operational, not on Home | `chance_outcome` `coaching_relationship.py:372`, `chances` `:491`, `judge` `:581`; shown only in My Coach's talk (`choose_next` `:728`); Home throws the talk away (`home_dashboard.py:41`) [checked] |
| 11 | Help vs alone vs used in games | Operational | `learning_state` `answer_memory.py:813` (six states), `found_in_games` `:883` [checked] |
| 12 | Strengths steer the plan | Partly | punish fields are read for praise and the coach file (`praise_talk.py`, `punish_rate_coaching.py`); not by `coach_game_pack.py` or the lead choice [checked by grep] |
| 13 | Event triggers for the AI | Missing | `needs_reading` `:887` has no product caller [checked] |
| 14 | Watch: mistakes, gifts, good finds, opening slot | Operational | `watch_session/picker.py:158`, `:211`; `opening.py:277` [GR] |
| 15 | Watch: whole combinations, endgame technique, plans | Missing | judged on one move, `try_move.py` [GR] |
| 16 | Watch: free exploration | Built; off by default in code | `coach_watch.py:58-59` reads `WATCH_EXPLORE`, default "0"; prod value not checked |
| 17 | Play from a chosen position | Operational | `coach_play.py:8734-8757` [GR] |
| 18 | Play position chosen from the lesson | Missing | no objective → position map [GR; memory note agrees] |
| 19 | Frozen AI-vs-code test | Free part done; paid part never run | AI_PICKS/FROZEN.txt; logs/12_run_opus_dry.log: "dry run: nothing sent" [checked] |

## 4. The smallest real slice

One student, one lesson, one loop. Every box below exists except the ones marked NEW.

```
new analysed games (or the lesson ends)              trigger: NEW, small (row 13)
   -> coach_reading builds the pack                  exists; ADD the current lesson,
                                                     its record, and strengths (rows 6, 12)
   -> AI letter: keep / finish / change, with refs   exists; ADD the review field
   -> code checks: facts (check_facts), the lesson   exists + NEW lesson rule
      has a two-sided field, a new letter cannot
      replace a live lesson (held_by_lesson)
   -> write_objective (suspected)                    exists
   -> Home: the one lesson, today = 2 rows           NEW page shape (Home scope)
        1. a position from his own chances           NEW builder over `chances` (exists)
        2. his next game, with the lesson in words   exists (play rows)
   -> his answer -> record_answer                    exists
   -> next game -> chances + judge -> "did it /      exists; NEW: shown on Home
      missed it" with two boards
   -> end rule: learned / dropped / replaced         NEW rule built on judge + learning_state
   -> lesson ends -> trigger the next letter         loop closes
```

This is the "Home is one lesson" scope plus coach-keeps-its-lesson, with an AI trigger added. It
needs no new store and no new detector.

## 5. Example: S01, current system and proposed system

S01 is Mohit's own account. I chose it because the product's own letter and Home exist for it to
compare with.

**Current system** [checked]:
- The code's pick on the older 20 games is "Keeping your pieces safe" (AI_PICKS/STEP1.md table).
- Home on 23 Dec (saved page, read with Mohit's OK that day):
  - the letter's lesson, "Before launching an attack, look for the opponent's forcing checks and
    captures";
  - beside it, six rows: a talk, the letter's position, a fork game to study, a fork look-back,
    a calculation test, and a coach game about missed mates;
  - nothing showed whether the lesson was working.

**Proposed system, input** [checked, local]:
- The frozen AI_PICKS packet for S01: 20 whole games with clocks, and every costly move with the
  position, the better move and the engine line (36,372 characters).
- Added by the slice (from logs/run4_s01_examples_fixed.log, today's threat rule):
  - threat chances: 290 handled, 36 missed (11.0%), with a miss in 23 of the 40 games;
  - 17 misses cost 200 or more; by phase: middlegame 19, opening 12, endgame 5;
  - opponent mistakes: 36 punished, 20 not;
  - piece safety: 190 handled, 11 missed (5.5%) [run3].

**Proposed system, AI output.** WRITTEN BY ME (Claude, in this session), NOT by the product's
model. It shows the shape and the checks. A real run needs Mohit's yes and costs money (section 6).

```json
{
  "strengths": [{"claim": "punishes most opponent mistakes",
                 "refs": ["count: 36 of 56 punished"], "confidence": "medium"}],
  "recurring_difficulties": [{
    "claim": "after an opponent move that attacks something, often plays his own move instead",
    "field": "opponent_threats",
    "refs": ["game 10 move 25: their Qxe3+, he played Kf1",
             "game 29 move 26: their Qg5, he played Ne4",
             "game 18 move 18: their Rb2, he played Bd4"],
    "across_games": 23, "confidence": "medium"}],
  "competing_explanations": [
    "does not look at their last move",
    "looks, but goes on with his own attack (the letter's reading)",
    "sees it, but has no safe answer and misjudges the line"],
  "unresolved_questions": ["which of the three, asked on two of his misses"],
  "current_objective_review": {"action": "continue",
    "reason": "the lesson is new; one answer is not enough evidence", "refs": []},
  "recommended_coaching_priority": {
    "learning_need": "answer their threat before his own plan",
    "objective_key": "opponent_threats", "status": "suspected",
    "student_words": "After each move they make, ask: what does it attack? Answer that first.",
    "suggested_teaching_approach": "last-move questions on his own misses, then a game"},
  "new_knowledge_opportunities": [],
  "abstain_reason": null
}
```

**What code checks, and what passes** [checked, local]:
- References: each one comes from a stored row (pulled by the script, not typed by hand).
- Chess fact: each miss is "the threat is still there after his move, and his move cost 50 or
  more", by today's rule (`_threat_met`, `move_observation_deriver.py:385`).
- Claim scope: 23 games out of 40, so a recurring claim is allowed. A single game would not be.
- Not passed yet:
  - whether "missed" is always fair. When their move is a check, the rule asks only whether the
    threat survived, not whether any move could have stopped it. This is the Q6 packet in the
    Home scope (my own check of about 50 calls, then Mohit rules on the 10 hardest).
  - the strength line rests on stored punish fields with no reviewed packet.

**What the student would see:** the Home scope's mocks, built from the output above.

## 6. Execution plan

| Task | Depends on | Reuses | AI calls | Code checks | Cost | Accepted when |
|---|---|---|---|---|---|---|
| T1 Home scope Q-answers + Q6 packet | Mohit's answers | `_threat_met`, engine | none | the packet itself | 0 | Mohit rules on the 10 hardest |
| T2 Week plan shows the one lesson | none | `current_lesson` | none | test: week step = lead | 0 | no page names a second focus |
| T3 Exercise builder from his chances | T1 | `chances`, `judge_try` | none | engine tier + field check | 0 | a lesson with no letter position still has row 1 |
| T4 "How it is going" on Home | T1 | `judge`, boards in `chances` | none | template only | 0 | one did-it and one missed-it board after a new game |
| T5 End rule | T1, data lock | `judge`, `learning_state` | none | per-field numbers locked on data | 0 | learned / dropped / replaced, each with a reason |
| T6 Letter reads its history + strengths, returns keep / finish / change | T2 | `coach_game_pack`, `check_facts` | 1 letter per trigger | refs exist, field allowed, held lesson | about $0.14-0.36 a call on Opus 5.5 (22 Dec review, prices of 3 Nov) | a test letter cannot replace a live lesson |
| T7 Trigger | T6 | `needs_reading` | same as T6 | coalesce: one letter per batch | weekly at most, per student | no page load calls a model |
| T8 AI_PICKS paid run | Mohit's yes, an API login | frozen packets | 66 | frozen judge | $3.30 likely, $9.55 cap (STEP1.md) | report against the frozen pass mark |
| T9 Rating by platform + time control | Mohit's decision | `rating_resolver` | none | one rating per surface | 0 | one number everywhere |

**Content gaps (real):** plans and structures for openings; endgame-technique and whole-line
calculation checks in Watch; an objective → practice-position map for Play [GR]; a king
"did it" field (needed for the letter's original king wording).

**Release risks:**
- the threat field's "missed" calls may be unfair (T1 settles it);
- per-field end numbers are not locked (T5);
- a model letter can still say something wrong in words (critic + `check_facts`, and the lesson
  rule limits what it can lead with).

## 7. What I will hand in as done

- **The page:** Home on S01-like data, phone and desktop screenshots, with exactly two rows on
  the lesson and one did-it / missed-it pair from a real new game.
- **Saved records:** the `coaching_topics` events for one full loop (letter → lesson → answer →
  new game → verdict → end or continue), read back from a local database, and no new collection.
- **Tests:** each task's own test failing on release-174 and passing on the branch; the full
  suites at base and head, with failing names compared; each run in its own log.
- **The Q6 packet:** my rulings on about 50 calls, plus Mohit's on 10.
- **Only after Mohit's yes and an API login:** the AI_PICKS report, with real cost, tokens and
  failures.

## The open Home questions, against the brief

| Home question | Does the brief answer it? |
|---|---|
| Q2 When does the AI write again? | **Mostly.** Section 21: on events (new analysed games, a changed explanation, a lesson completed, a method not working, sustained progress), coalesced. Mohit still sets how many games and the spend. |
| Q3 No exercise left: keep the lesson? | **Yes.** Section 10: change the method, not the objective. Section 12: record the gap, never swap in an unrelated puzzle. |
| Q5 Wording: threat lesson (B) or king lesson (A)? | **Yes, it points to B.** Section 15B's own example is "Understand what your opponent is threatening before committing to your own plan". Section 12 maps it to last-move questions. Mohit confirms. |
| Q7 Reply box on Home? | **Yes.** Section 15E keeps "Ask your coach", with questions from the student's own evidence. |
| Q8 Does the rating leave Home? | **No.** The five Home questions in section 15 leave the rating out. Section 25 only says how to compute it. This still needs Mohit. |

## v2: answers to the coordinator's review (24 Dec)

### 1. "Learn": teaching something new (brief section 14)

A picker for new ideas already exists. `curriculum_map.next_new` (`:825`) picks the next new idea
from the curriculum map, after `ready_ideas` (`:764`) and `prerequisites_shown` (`:741`) check
what the student has shown [checked]. It is narrow in practice: on the older games, 9 of 11
students were offered fork as their new idea (AI_PICKS/STEP1.md table) [checked].

Content that exists in `backend/data` [checked by listing; quality not checked]:
- `opening_curriculum.json`
- `endgames.json` (10 lessons)
- `traps.json` and `trap_school.json`
- `first_steps_classes.json`
- `board_geometry_lessons.json`

I found no strategy lessons as content. Ideas like an open file or an outpost exist only as
detectors, not lessons (`detector_quality.py`, `concept:*` ids) [checked].

**New task T10, "Learn when a lesson ends or the student is strong".**
- When the end rule says "learned", or the letter's review says the student is strong in the
  lesson's area, the next lesson may be a NEW idea from `next_new`, not only a repair.
- `next_new` already respects prerequisites. T10 adds:
  - its choice, with its reason, as the letter's `new_knowledge_opportunities`;
  - the rule that a new idea leads Home only through the same lesson rule. A curriculum idea
    counts through answer memory (positions done alone), and through its game field where one
    exists.
- No AI decides the content. The letter may say which offered idea fits the person.
- Depends on T5 (end rule). Cost: none beyond T6.
- Accepted when: a student whose lesson ends learned is offered a new idea with a stated
  reason, and it is not fork by default.

### 2. Section 26 situations and section 19

| Situation | Task | How it is tested |
|---|---|---|
| Knows forks, misses them in games | T6 + T5 | answer memory "done alone" with game chances missed → the letter must not prescribe more of the same puzzles (fixture test) |
| Loses advantages | **later** | no validated split of a missed tactic from a failed conversion |
| Time trouble | T3/T4 on the clock field | `time_management` counts once per game (Plan grade) |
| Struggles in quiet positions | **later** | no validated planning check (GR: quiet stops are only "partly") |
| Strong tactically | T10 | strong review → a new idea, not repair |
| Explanation contradicts the assessment | exists + T6 | `llm_explanation_code` changes the method (`METHOD_DEVELOP`); T6 test: the next letter reads it |
| Returns after five games | exists + T4 | `chances` over every new game since the last visit; T4 test with five games |
| An isolated mistake | exists (release-174) | `held_by_lesson`: one game cannot replace the lesson (test exists, test_one_lesson_at_a_time.py) |
| Too little evidence | T6 | the letter may abstain; a game with no chance is never progress (`judge` no_chance) |
| A needed lesson does not exist | T6 | the need stays as a suspected objective, marked "no content"; it cannot lead Home (lesson rule) |

**Section 19, Progress and parents: later.** It comes after T5, because Progress needs the
lesson log (learned / dropped / replaced, with reasons) that T5 writes. The parent report
should reuse the academy report (academy pilot build) [not checked this session].

### 3. T6 cost: which model

The letter runs on `gpt-6-luna` by default (`coach_reading.py:47`), set by
`COACHING_CONVERSATION_MODEL` [checked].
- Measured on the 4 trial letters: 9 calls and 299,925 tokens, about 75,000 tokens a letter
  (the API's own counts, from my 22 Dec notes). The split into input and output was not
  recorded.
- The price of `gpt-6-luna` is not checked.
- If the letter ran on Claude Opus 5.5 ($4 in / $20 out per million): between $0.30 (all input)
  and $1.50 (all output) a letter. That is an upper and lower bound, not a measurement.
- The $0.14-0.36 in the T6 row was for a 15-30k token packet, smaller than today's letter.
  Read it as "if the packet is cut to that size".

### 4. Can the Q6 packet come from the local copy?

**Yes.** The local copy holds, for every move, the position before, the move, the opponent's
previous move and the cost. Those are all that `_threat_met` and `_is_good_enough` need. I
already ran today's rule on it (logs/run3, logs/run4). The engine check of "could any move have
answered the threat" runs on a local Stockfish
(C:\Users\MIISCO\chess-tools\engine\stockfish).

Limits:
- the rows were derived on 4 Dec and pulled on 15 Dec. I re-judge the threat with today's rule,
  so the old stored verdict is not used;
- 11 people, 40 games each. That is 3,776 judged threat chances (logs/run3, S08 left out), far more than 50 are needed.

The same copy also answers the "how often per game" read: about eight or nine a game (logs/run3). So of
the three live reads in the Home scope, only "is game 8 move 22 a threat chance" is left. The
letter game is newer than the copy [not checked]. That read is optional: the lesson's exercises
come from the chances either way.

### 5. T2 can start first

T2 (the week plan shows the one lesson) depends on nothing else here. It can start the moment
Mohit signs the Home scope.

## Correction (24 Dec, same day)

The first counts (logs/run1 and run2) were wrong. The product's "good enough" test reads a
move's `evaluation` field (`move_observation_deriver.py:198-202`). On the local rows the same
value is stored as `execution_quality` (`:1477`), so my script saw no grade. That made every
unanswered threat count as missed, even a fine move. Re-run with the field mapped
(logs/run3, run4):
- miss share: 5.0% to 11.0% across the 11, not 10.6% to 19.4%;
- S01: 36 missed, not 70, and still the highest of the 11;
- judged chances: 3,776, not 4,183.
The numbers above are corrected. The conclusions do not change: S01 is still the highest, and
the chances still come often enough to make the "resolved" starting picks fire on luck.
