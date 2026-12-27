# Scope: the safety check lesson (piece-safety habits and the blunder check, by evidence)

Status: **DRAFT, awaiting Mohit's sign-off. No code until signed.**
Source: Detector-to-Coaching Map, REPORT.md items 1 and 2 (branch `detector-coaching-map`).
All numbers are from the local cohort copy: 11 students, pulled 15 Dec, move_observations schema 27. Logs are in `chessguru_tasks/DETECTOR_COACHING_MAP/`.

## 0. What already exists (audit, done before anything else)

| What | Where | What it already does |
|---|---|---|
| Four thinking-habit classes | `first_steps_classes.json`: captures, threats, loose_pieces, before_you_move | Watch, Practice, Play it, Check, all in toy positions ("tap every capture"). "Before every move" teaches the student's OWN checks, captures and threats. Nothing asks what the opponent can do after the student's move. |
| The 1199 cap | `curriculum_map.offered` / `_in_window` / `needed_habits` | **It is already evidence-gated.** Off the beginner path, a habit reaches a student at any rating when the evidence says "needs" (Mohit 15 Dec, fixed 20 Dec). The rating ceiling only applies to the beginner path and to a class merely started. |
| The evidence rule | `curriculum_map.habit_status`, `player_behaviour_reading.needs_drill` | The last 10 games on the student's own. A per-chance miss rate against Mohit's 25% bar or the peer band, at least 20 chances, and only counts at Plan grade. Today only loose_pieces is Plan grade; captures and threats are Shadow, so their games never decide. |
| Practice after a class | `curriculum_map._practice`, `habit_positions.json` | Three Lichess positions ("win_free" 2,727, "save" 552), not the student's own. |
| Own-positions-first practice | `board_geometry_service.find_practice_items` (release-175) | The student's own missed positions first (one per game, same board once), then Lichess positions checked by the engine (`objective_practice.endorse_target`). |
| Coach memory | answer memory (`answer_memory.py`, six states), `coaching_topics`, `learning_sessions` | Topic `lesson:<idea id>`. Handled and missed chances per habit already come from `curriculum_map.habit_chances`. |

**What the evidence rule says today, per student** (`scope1_habit_probe.log`, the product's own functions on the local copy):

- loose_pieces = **keeps** for all 11. captures and threats = **cannot tell** for all 11 (Shadow).
- If captures and threats were allowed to decide: only S03 captures = needs (12 of 35). threats = keeps for all 11.
- Yet in each student's last 10 games, **22% to 65% (median 51%) of costly moves** are ones where the student's own move let the opponent win material that was not winnable before the move. That is 0.9 to 3.6 such moves per game (median 2.2). This is the blunder check. **Caution (28 Dec):** blind board labels show that this count (rule v3) over-counts by about half, so the true figures are lower. A v4 is being built (open question 3). The blunder check being the biggest single cause is not yet re-checked under v4.
- These shares come from a fresh engine search plus material counted along the engine's lines, not from the detectors. They count only losses the move made new (null-move check, 28 Dec). An earlier count without that check (60% median) is superseded. The detector-based count (my first draft said "51% to 71%") was measured against the engine and refused: it is right only 33% to 72% of the time. See [safety_check_gate_authorisation.md](safety_check_gate_authorisation.md).

**So "open the existing steps by evidence" does not cover it.** The machinery is there, but its question is wrong for this job:

- It asks how often the student misses a chance. A student who handles 95% of loose-piece chances reads "keeps".
- The coaching question is what is costing the student games. The 5% that slip through are most of their losses.

**Decision: EXTEND, not PARALLEL.**

- Keep `offered` / `needed_habits` / `habit_status` and add one more kind of evidence: **costly misses per game**.
- Add one new habit to the same map: the blunder check.
- No new store, no new page type.

## 1. What it is

When a student's own recent games show that most of the pieces they lose go in one of a few simple ways, the coach teaches that one habit, at any rating. Those ways are:

- the opponent had a strong answer to the student's move
- a threat was left standing
- a piece was left loose
- a free capture was missed

The lesson uses the student's own lost positions first, then positions from other games that the engine has checked. After that, the coach watches the next games and says plainly what the student did and what they missed.

The new piece is the **blunder check**: "before you play your move, find their best answer". It is the biggest single cause of costly moves for every student in the cohort.

## 2. What the student sees

Home stays one lesson plus proof: no list. The student text has no numbers.

```
┌──────────────────────────────────────────────────────────┐
│  Your coach                                              │
│                                                          │
│  In your last games, most pieces you lost went right     │
│  after your own move: your opponent had a strong answer  │
│  ready. Today we practise one habit: before you move,    │
│  find their best answer.                                 │
│                                                          │
│  [ Start: check their answer ]          a few minutes    │
│                                                          │
│  From your last game                                     │
│  ✗ Near the end, you moved your rook and their knight    │
│    took your pawn. That was the answer to look for.      │
└──────────────────────────────────────────────────────────┘
```

When the last game had no costly answer missed, the proof line says only that, and only if the game had enough real chances (see section 3, item 6):

```
│  From your last game                                     │
│  No strong answer got past you in this game.             │
```

The blunder check never shows a ✓ line. V1 cannot see a move the student chose not to play (section 4), so "you checked their answer" would be a claim we cannot prove. A ✓ line comes only from the three habits that `habit_chances` already counts (captures, threats, loose pieces), for example: "✓ You took the free pawn your opponent left."

The lesson uses the same lesson rule as the habit classes: Watch, Practice, Check alone, recall the next day.

```
Watch      Your game: you played Bd3. Their answer, cxd4, won a pawn.
           (board, arrows: your move, then their answer)

Practice   Your position. You want to play Bd3.
           "What is their best answer?"  -> the student plays it on the board
           "Now find a move that keeps everything safe." -> any engine-approved move

Practice   Same, from other players' games (engine-checked)

Check      A new position, no help.
Tomorrow   One position again, no help.
```

## 3. In scope (V1)

1. **A new evidence kind in `habit_status`:** costly misses per game in the habit's group.
   - Last 10 games on the student's own, at least 100 cp.
   - Counted by the engine-material rule ([safety_check_gate_authorisation.md](safety_check_gate_authorisation.md), section 4): a fresh engine search plus material along the engine's lines. The detector groups are not used; they were refused.
   - It sits beside the per-chance rate. Either one can say "needs".
   - V1 opens on it only for the blunder check, and for loose pieces if open question 1 locks a cut-off that 10 games can carry. For threats and captures, 10 games cannot separate students from any useful cut-off (authorisation, section 5).
2. **A new habit idea `steps:blunder_check`** in `curriculum_map`, in the basics family, with no rating ceiling. It is offered only by evidence, like the other habits above 1199.
   - Topic: **`lesson:steps:blunder_check`**. It passes the topic rule (coaching_relationship.py:148).
   - It never writes to or reads `calculation_depth`, which answer memory refuses as evidence (answer_memory.py:210).
3. **The blunder-check lesson content**, in the same format as `first_steps_classes.json` (Watch, Practice, Check, recall):
   - Own positions come from the student's costly moves that the engine-material rule counts as a blunder check. Each must pass:
     - the answer shown is the engine's best reply, and its line wins at least one pawn of material, or mates
     - the accepted safe moves are the engine-endorsed set
   - Lichess positions: the position before the puzzle's first move, which is the opponent's mistake in the puzzle. "If you play this, what is their answer?" The answer is the puzzle's solution, endorsed by the engine as in release-175.
4. **Practice for the existing habit classes:** the student's own costly positions first, then the existing `habit_positions` pools. This applies to every student; under 1200 it replaces nothing, it only adds the own positions first.
5. **Which lesson leads:** the habit whose group costs the student the most costly moves per game in the last 10 games. One lesson at a time on Home. Today that is the blunder check for all 11 students.
6. **Did and missed in later games:**
   - For the three counted habits, the existing `habit_chances` (handled / missed). Only these can give a ✓ line.
   - For the blunder check, only the miss side: the costly blunder-check moves in each new game, shown as one ✗ line (the most costly one), counted by the engine-material rule.
   - When a game has no blunder-check miss, the line "no strong answer got past you" is shown only if the game had at least CHANCE_FLOOR real chances. A real chance is a student move in a live position (stored eval within 3 pawns either way) after which the opponent has a capture. CHANCE_FLOOR is set from data (`scope3_gate_validation_run3.log`, all 40 games of each student):
     - Games with at least one costly blunder-check miss had a median of 16 real chances. The 10th percentile was 7.
     - Proposed floor: 7, so a clean game must have had at least as many chances as nine in ten of the games where a miss happened.
     - Of 91 games with no miss, 71 reach the floor.
     - This was measured with the refused detector count of misses. It is re-locked with the engine-material rule under open question 1 before any code.

     Below the floor, nothing is said.
7. **Coach memory:** answers go to answer memory under the lesson topic, and the six states apply. No new collection.

## 4. Out of scope (V1)

- **Changing the beginner classes' toy positions.** Whether a 1200+ student should skip Watch and Practice and go straight to their own positions is open question 2.
- **The threat habit from the CG-13-16 detector.** It rests on a known defect (detector_catalogue.py:552-569; the fix is pending on Game Review's branch). V1 counts threats with the existing threat axis only (`axis:threat_answered`, curriculum_map.py:510 and 529), as `habit_chances` already does.
- **The counting lesson** (attackers against defenders). It is REPORT item 5, a separate scope. Counting rarely leads: 0.3 costly misses per game at the median.
- **A "handled" count for the blunder check.** Knowing when a student avoided a move that would have been refuted needs multi-PV, which is not stored (candidates are stored on 14 of 24,574 analyses; see `detector_coaching_map.csv`, CG-16-01). V1 proof is the miss rate per game only.
- Any per-student claim about why the student misses (time, mood, personality). Only board facts.
- Any new page, store, email, or change to Game Review.

## 5. Success criteria

Behaviour, not activity:

1. **Prevention.** Among students who finish the blunder-check lesson, costly blunder-check moves per game fall in their next games compared with the games before.
   - Read per student and pooled.
   - At the cohort median of 2.2 per game (engine-material rule, new losses only), seeing one student's rate halve takes about 21 games before and 21 after (two-sided 0.05, 80% power; 47 / 2.2). So the first per-student reading comes after about 21 games, and pooled readings come sooner.
   - The target number is open question 4.
2. **Retention.** At least half of those who reach `solid_alone` on `lesson:steps:blunder_check` are not `slipped` on the next-day and later recall.
3. **Honesty.** No student is offered a habit their games show they keep. Every ✓ and ✗ line points at a real move, confirmed by the engine-material rule.

## 6. Open questions

1. **Evidence floor.** Students passing each cut-off: costly misses per game, last 10 games, engine-material rule (`scope4_engine_rule_probe.log`):

   | habit | 0.3 | 0.5 | 1.0 | 1.5 | 2.0 |
   |---|---|---|---|---|---|
   | blunder check (new losses, 28 Dec) | 11 | 11 | 10 | 10 | 8 |
   | loose pieces (new losses, 28 Dec) | 11 | 10 | 6 | 2 | 0 |
   | threats (27 Dec rule, not re-measured) | 9 | 8 | 1 | 0 | 0 |
   | captures (27 Dec rule, not re-measured) | 11 | 9 | 1 | 1 | 1 |

   - The blunder check has almost no cliff. One student is under 1.0 per game (0.9); everyone else is at 1.5 or more.
   - With 10 games: the blunder check at 1.0 is clear for 9 of 11, and loose pieces at 0.5 for 6 of 11. Threats and captures at 0.5 were clear for only 1 of 11 each, so they wait (coordinator, 28 Dec).
   - The detector-based table in my first draft is withdrawn.
   - *Why open:* this is a lock-via-data decision, not mine.
   - *Unblock:* Mohit picks the question ("costly enough to teach" vs "worse than peers"), then /lock-via-data runs the candidates on the local copy and locks one.
2. **Above 1200, skip the toy Watch and Practice and go straight to own positions?**
   - *Why open:* it is a teaching judgement.
   - *Unblock:* Mohit decides; a blind second Claude reviews three sample lessons.
3. **Gate grade.** Measured in [safety_check_gate_authorisation.md](safety_check_gate_authorisation.md).
   - The detector-based rule is refused: precision 33% to 72% against a fresh engine. Hand reads show "free" captures that were not free, and missed chances of the student's own counted as blunder checks.
   - The reviewer chose way (b) on 28 Dec. The rule now counts only losses the move made new. It is reproducible: the engine's memory is cleared for each move.
   - The blunder check counts 94.6% of Lichess blunders that had no threat before them (87 of 92, depth 20) and 1.0% of quiet student moves.
   - Loose pieces count 92.2% of hangingPiece puzzles with no threat before them (59 of 64) and 1.0% of quiet moves.
   - Blind board labels (28 Dec, valid labeller, controls2 passed 6/6): rule v3's corrected precision is 44% to 50% (95% interval about 31% to 66%). **v3 fails.** The main cause: 63 of the 80 over-counts leave the mover no worse off than passing.
   - A v4 is planned: "worse than passing by a pawn", or "a new loss in place of an answered threat". Its paper estimate on the same items is 69% to 83%, not yet validated.
   - *Unblock:* build v4 in research scripts, run its checks, then a fresh blind sample. Until then the rule is Shadow, and the scope's per-student figures (2.2 per game, 51%) are v3 figures and overstate.
4. **The success number.** How large a drop counts.
   - *Unblock:* Mohit, after seeing the power line above.

## 7. Before any code

- Mohit signs this scope, typed in a window.
- Open question 1 is locked by /lock-via-data on the local copy.
- Open question 3: the engine-material rule has a grade that lets it decide a plan, recorded in `detector_evidence` / `detector_quality` with its measurement.
- Check open PRs and branches touching `curriculum_map.py`, `daily_plan.py`, `habit_positions`, `first_steps_classes.json` and `answer_memory.py` before the first edit.
- /audit-pre-code runs before the first file.
