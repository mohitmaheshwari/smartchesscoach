# Watch the game with the coach — scope

Status: DRAFT for Mohit's sign-off, 2026-12-01. No code.

Asked for (Mohit, 2026-12-01): a coach that goes through each whole game the
way a streamer does, not only the mistakes, showing positions, moves,
patterns, rules and things that are easy to remember. He liked the prototype
(https://claude.ai/artifact/ULXbqW8q6GpkStQML53hyS, hand-written for one game)
and asked how it can work on every game: "use existing whatever is before
building anything new".

The short answer: almost everything the prototype says already exists for
nearly every game. What is missing is a way to play it out on the board, one
stop at a time.

## 0. What already exists

Read on origin/working-code 138fe6db5, and measured on production with a
read-only login, 2026-12-01.

| Piece | What it already does | Used for |
|---|---|---|
| The game story (`services/game_story.py`, `game_ledger.py`, `game_story_plan.py`; signed 2026-10-22) | Written when the game is analysed. A timeline of who was better at every position, a ledger of the moments that mattered for both players (each marked as happened or only could have), and a plan: a start, a middle and a finish, three to six moments, and a lesson only when the game earned one. Rules write every word, no model, no numbers. **497 of 500 random analysed games have it stored** (schema v8). | **The spine.** Which stretches to play through, where to stop, what to say at each stop, the closing lesson. |
| The story on screen (`GameStoryPanel.jsx`, top of `/game/:gameId`) | Shows the same plan in two reading modes, "Story" and "Coach notes". Each line opens that move in the walkthrough. | The session becomes a third mode of the same panel: "Watch". |
| The why engine (`GET /coach/why/{game}/{move}`) | Explains why the better move was better, from the board and the engine, put into plain English by the checked words layer. It wrote the prototype's Qd2 sentence by itself (`tests/test_reasoning_shared_answer.py`). On 80 random mistakes (2026-11-27) it had a reason for 65. | The reason at a stop. |
| The line board (`useLineBoard`, `LineBoardPanel.jsx`; signed 2026-11-18) | The player plays any move from a game position and the coach answers every move. | "What would you play here?" and the side lines. |
| The reflection taps (`PersonalizedReviewCoach.jsx`, `/reflect/v2/game-review-tap`; built 2026-11-10) | Before explaining, it asks the player to tap what they saw, then answers what they said. | The question at a stop that has a review chapter. |
| Think times (`move_time_analyzer.attach_move_times` → `time_spent_seconds` on each of the player's moves) | Stored when the game is analysed. **488 of the same 500 games have it.** | The clock stop ("you thought a long time here, then played fast"). |
| Review chapters (`game_review_planner.py`) | Picks the turning point, what you understood, missed chances and knowledge gaps. A "you keep doing this" chapter needs plan-grade evidence (`game_review_planner.py:131-150`). | A second opinion on which stops matter (see open question 2). |
| Ways in: the Lichess instant review link and the home "last game" card | Both open `/game/:gameId`. | They open the session instead of the plain page (open question 4). |
| The coaching room look (`docs/coaching_room_all_pages_scope.md`, approved 2026-09-22) and the one chessboard (all boards migrated 2026-11-26) | The app's look and its single board component. | The session uses both. The prototype's look is only a reference. |
| Checkers by smartchesscoach-66 (`narrator_claim_verifier.py`, `detector_claim_verifier.py`, `stored_line_verifier.py`, simulated players in `simulate_and_review.py`) | Check text against the board, check stored lines, and play games with a known fault. | Checks and tests. None is new code for this scope. |

| Maia-2, "what a human at this level plays" (`human_behavior_engine.Maia2Provider`, `enrich_move_evaluations_with_human_chess`, model verified 2026-10-24) | Built and governed, but barely stored: **35 moves across 150 random analysed games** carry its evidence (measured 2026-12-01). It ran locally at about 13 ms a position (memory, 2026-11-30, not re-run). | **The human ideas** (added 2026-12-01, see section 1). It has to be run; it is not sitting in the data. |
| Proven pattern names (the detector bus; recall measured 2026-11-30 on Lichess labels: mate 100%, free piece 96%, fork 64%, skewer 49%) | Names what a position holds, only where a cleared detector proves it. | Naming where a human line ends up, so it is remembered. |

Not reused: the old plan mode (`POST /analyze-plan`). It had 0 calls in the
nginx logs (`docs/play_any_line_scope.md`), and the line board replaces it.

**Overlap:** the story, the reasons, the side lines and the questions all
exist. **Genuinely new:** turning the stored plan into a sequence that plays
itself out on the board, stopping, asking and waiting. **Decision: EXTEND** the
game story panel and the review page. No new page and no new chess judgement.

## 1. What it is

**Mohit's correction, 2026-12-01.** The review already shows what was played and
the best move for both sides. That is not the human part. The human part is
the moves players at this level *naturally* play in a position, played out to
where they lead, so the viewer learns a pattern they will meet again. Chess
is memory: see a pattern once and you may use it next time. So each stop
shows up to two such natural moves, picked by Maia at the player's level,
each played out with the engine's replies. A natural move is shown only when
its line ends in something a proven detector can name (a fork, a mate, a
trapped or free piece) or in a clear material swing, or when it is a natural
move that works. Otherwise it is left out.

On the game review page, a "Watch with coach" button plays the game back like
a coach sitting next to you. It plays quickly through the quiet stretches,
saying one line as it passes a moment from the game's story. It stops at the
few moves that mattered. At each stop it first asks what you would play, and
you answer by moving on the board. Then it shows the better move and says
why, lets you try a side line, and takes it back. It points out when you
thought for a long time or played too fast. It ends with the game's lesson
and a short notebook card. Everything it says already comes from the game's
stored story, the why engine and your stored think times. When the coach has
no reason for a move, it says so instead of making one up.

## 2. What the player sees

Game 63ad0830 (the prototype's game). Text marked *(real)* is the production
output stored or produced today. Text marked *(new)* is what this scope would
add. Its wording follows the same rules: short sentences, no numbers.

```
┌ YOUR LOSS ─────────────────────────────── [ Story | Coach notes | ▶ Watch ] ┐
│                                                                             │
│  board plays moves 1–17 quickly         ▸ The Sicilian Defense gave a      │
│  think-time strip under the board          level position.          (real) │
│                                                                             │
│ ── STOP 1 · move 18 ────────────────────────────────────────────────────── │
│  board frozen before 18.Qd2                                                 │
│  "Your move. What would you play here?"                              (new) │
│     → you move a piece on the board (line board)                           │
│  "You played Qd2. Qd2 gave them a big chance. Nc4 was strong for            │
│   them, but they played Bb4."                                       (real) │
│  "d6 was the move. Both moves allow Nc4, but after d6 you answer it         │
│   with Qb3 and trade queens. After Qd2, your queen is no longer on          │
│   c2, so Qb3 is not possible."                     (real, why engine)      │
│   [ Show me Nc4 ]  plays Nc4 Qb3 Qxb3 axb3 with pen arrows, then           │
│                    takes it back                                    (new)  │
│                                                                             │
│  board plays on    ▸ Rc1 gave them a big chance. g5 was strong for         │
│                      them, but they played Ba3.                     (real) │
│                    ▸ They went wrong with Ba3, and you found a good        │
│                      answer: Na4.                                   (real) │
│                                                                             │
│ ── STOP 2 · the clock, moves 19–23 ─────────────────────────────────────── │
│  "You thought for a long time over these moves. Then the clock ran          │
│   out."                                   (new, from stored think times)   │
│                                                                             │
│ ── THE FINISH ───────────────────────────────────────────────────────────── │
│  "You ran out of time."                                             (real) │
│  KEEP THIS                                                                  │
│  "Your opponent let you off more than once. A stronger player will          │
│   not, so look for their best reply before you move."         (real lesson)│
│  notebook card: the stop-1 position, the better move, the lesson     (new) │
└─────────────────────────────────────────────────────────────────────────────┘
```

When the why engine has no reason for a stop (*real*, from the review card):
"d6 was the stronger move here. I can't put the reason into words yet." A
game whose plan has no stop-worthy moment gets a short session: the story
lines, the clock stop if it applies, and the finish. It is never padded.

## 3. In scope (V1)

- A **session script**, assembled when the page asks for it from what is
  already stored: the game's story plan, its review chapters and its think
  times. It lists the stretches to play through, the lines said while passing,
  the stops, and the closing card. Nothing is computed at analysis time, and
  no new chess judgement or detector is added.
- **Stops** are the plan's moments, at most three full stops per game. The
  plan's other moments are said in one line while the board plays past.
- At each stop, in this order: the question, the player's answer on the line
  board, the stored story line, the why engine's reason (fetched when the
  stop is reached, the next one fetched in advance), an optional side line
  played and taken back, then continue.
  - Where the stop has a review chapter with reflection taps, the taps are the
    question.
  - Where there is no chapter, the question is "What would you play?" on the
    line board.
- A **clock stop** when stored think times show a long think or a fast
  stretch next to a stop or the finish. It states only what the times show,
  in words, never as a cause.
- **Labels and no early answers:** every side line is marked as "what
  happened" or "what could have happened". The better move is never shown
  before the player has answered the stop's question.
- **"Watch"** as a third mode in `GameStoryPanel`, using the one chessboard and
  the coaching room look, with pen-style arrows and rings drawn over the board.
  The player can pause, skip a stop, or leave at any time.
- **Checks before release:**
  - every said sentence comes from the stored plan or from `/coach/why`
    (already checked), and the new script sentences pass
    `narrator_claim_verifier`;
  - side lines pass `stored_line_verifier`.
- **Behind a per-user flag.** Mohit's account first.

## 4. Out of scope (V1)

- New explanations of plans or pawn structure. No answer key exists for them
  yet; they wait for the objective-graph definition in the detector programme.
- Any new detector, or any change to what the story plan picks or says.
- New words written by a language model at the stop. The words come from the
  plan's rules and the why engine's already-checked words layer.
- Any count or share of players ("7 of 10 players play this"). Maia at the
  player's own rating is too loose for a number (memory, 2026-11-13). The
  words say "a natural move here is", never how many play it.
- The prototype's "how did it feel?" chips. Nothing would read the answer yet.
- Ghost pieces and crossed-out moves from the prototype. Arrows and rings
  only.
- Voice or audio, and a separate phone app.
- Academy coach pages, and shared games.
- Building scripts ahead of time in the analysis workers. Read-time assembly
  first, and move it only if the measured wait is bad.

## 5. Success criteria

- **Truth:**
  - on 30 random analysed games, every sentence of every session is read true
    on the board;
  - smartchesscoach-66's simulated players: a player with one known fault gets
    stops about that fault, and the player with no pattern gets no "you keep
    doing this" line.
- **Coverage:** of 100 random analysed games, how many get at least one full
  stop, and how many stops have a reason from the why engine. Reported, not
  hidden.
- **Behaviour.** Before the flag goes on, the baseline is 9 of 26,476 games
  ever marked reviewed. With the flag on for real players, for two weeks, from
  the analytics events:
  - the share of sessions started that reach the finish;
  - the share of stops where the player answered the question before
    skipping.
- No new test failures.

## 6. Open questions

1. **How many full stops?**
   - *Why open:* the plan holds three to six moments. Three is a guess.
   - *Unblocking step:* measure how many moments the stored plans hold and how
     long a session takes, then lock the number with data.
2. **When the story plan and the review chapters pick different moves, which
   one leads?**
   - *Why open:* not measured.
   - *Unblocking step:* count how often they disagree on 100 games, and show
     Mohit three examples.
3. **When the why engine's better move is not the stored best move, which
   move does the stop name?**
   - *Why open:* on game 63ad0830 the stored best is Rhe1, while the why engine
     compared Qd2 with d6. Both are good moves, but a stop that names one and
     explains the other is wrong.
   - *Unblocking step:* measure how often this happens, and pick a rule with
     Mohit.
4. **Should the Lichess instant review link and the home card open the
   session directly, or the page with the button?**
   - *Why open:* Mohit's call.
5. **Can smartchesscoach-66's simulated games run through the story pipeline?**
   - *Why open:* not checked. They may not be stored in the analysed-game
     format.
   - *Unblocking step:* run one.

6. **How often does a natural move's line end in something worth
   remembering?**
   - *Why open:* not measured, and this is the hard part.
   - *Unblocking step:* the probe in section 7.

## 7. Before any code

- **The probe comes first.** Run Maia at the player's level on every stop of
  10 real games (the prototype's game first). For each natural move, take the
  engine line and what the detectors name at its end. Read the results with
  Mohit. Read-only, in a throwaway container.

- Mohit signs this document.
- No open PR or branch touches `GameStoryPanel.jsx`, `GameDecryptionV5.jsx`,
  `LineBoardPanel.jsx`, `useLineBoard` or `PersonalizedReviewCoach.jsx` (check
  again at the time).
- Open questions 1 to 3 are measured and answered.
- A dry run, with no writes: print the session script for 10 real games and
  read them before any screen is built.
