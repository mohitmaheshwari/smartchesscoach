# Watch the game with the coach — scope

**Status:** Sections 0–7 SIGNED by Mohit, 2026-12-03. **Section 8 (the opening and
traps) SIGNED 2026-12-04**: Mohit, "you do what is recommended for a good coaching for a
1000 to 1500", which delegates the two open calls; answers in 8.6, build notes in 8.8.
**Section 9 (what the coach stops on) SIGNED 2026-12-04.** Version 3, 2026-12-03. Replaces the
2026-12-01 draft, which ruled out model-written words and voice. Two probes since
then showed that the natural moves, the traps in them, and a model writing the
words behind the board checks are the whole value.

**The screen design is the Round 2 probe page:**
https://claude.ai/artifact/5DhdjcbZi6iayynu6MuQdM. The site version keeps its
player and drops its research parts (stats table, facts box, held stops).

## 0. What already exists

| Surface | What it already does | Overlap |
|---|---|---|
| Review page `/game/:id` (LabV2 → GameDecryptionV5) | Each mistake card: the move played, the better move, for both sides, with arrows | Shows *the* best move. It never shows what players at this level naturally play, or where those moves lead |
| `GameStoryPanel` (Story, Coach notes) | The stored story plan: chapters, moments, lesson | Tells the game in words. No board walk-through, no lines played out |
| The one chessboard component | Every board on the site | Watch must use it, with arrows passed by brush name (hex colours silently turn blue) |
| Line board (`useLineBoard`, `LineBoardPanel`) | The player moves pieces, the coach answers | Reused for "answer by moving a piece" |
| `backend/scripts/why_queue_worker.py` | Claims jobs on prod over ssh, does the work on Mohit's PC, writes results back | The same pattern runs the Watch worker |
| Probes R1 and R2 (scratchpad `probe_watch/`) | The working pipeline: natural moves, lines, traps, stop picking, script writing, checks | Moved into the backend as is |

**Measured on the prod server today:** Maia-2 is installed in the backend
container (`/opt/chessguru/human_chess/models/rapid_model.pt`) and the Anthropic
SDK is installed, but there is **no Claude API key** and only about **1 GB of
free memory** (15 GB total, 4 cores). So V1 writes scripts on Mohit's PC.

**Decision: EXTEND.** Watch is a mode of the existing review page, not a new page.

## 1. What it is

The player presses Watch and replays their game with a coach beside them. Where
they played what stronger players play, the coach says nothing and the board
moves on. At up to three moments per game it stops and asks what they would play.
Then it plays out, on the board, the moves players at their level naturally
choose and where those moves lead: the fork that a natural move walks into, the
trap a good move sets, the piece a natural reply loses. It ends each stop with
one thing to remember. The chess (which moves, which lines, what they win) is
decided by code. The model only turns those facts into short, plain sentences,
and every sentence is checked against the board before anyone sees it.

## 2. What the player sees

A real stop from Round 2 (game 10b77225, move 22, the player's own move; read
true by hand).

```
┌ /game/10b77225 ───────────────────────────────────────────────────────────┐
│  [ Story | Coach notes | ▶ Watch with coach ]                              │
└───────────────────────────────────────────────────────────────────────────┘

┌ WATCH ─────────────────────────────────────────── [voice off] [✕ close] ┐
│                                                                          │
│   ┌──────────────────────────┐     Moves 1–21 play quickly, the          │
│   │                          │     coach is silent                       │
│   │     board, full width    │                                           │
│   │     on a phone           │     ● STOP 1 of 3 · move 22               │
│   │                          │                                           │
│   └──────────────────────────┘     What would you play here?             │
│                                    [ I'll move a piece ]  [ Show me ]    │
│                                                                          │
│   NATURAL AT YOUR LEVEL (red arrow)                                      │
│   A natural move here is Kxf2. It looks like a free rook.                │
│   But suppose they reply Bc5+. That is a fork, and after Qxc5+ Nxc5      │
│   you have lost your queen.                                              │
│                                                                          │
│   STRONGER PLAYERS · IN THE GAME (green arrow)                           │
│   Stronger players look at Qxf2. That is what you played.                │
│   After Bc5 Be3 Bxe3 Qxe3 you lose a bishop. They lose a rook and a      │
│   bishop, and you are better.                                            │
│                                                                          │
│   ┌ REMEMBER ─────────────────────────────────────────────────────────┐  │
│   │ Before you take a free piece with your king, look for a check     │  │
│   │ that forks.                                                       │  │
│   └───────────────────────────────────────────────────────────────────┘  │
│                                                                          │
│   [ ◀ Replay stop ]   [ Next ▶ ]          board plays on to the next stop │
└──────────────────────────────────────────────────────────────────────────┘
```

- Each line plays on the board while its words show, under a coloured label:
  *In the game*, *Natural at your level*, *Another natural move*, *Stronger
  players*, *Trap*. Then the board snaps back to the stop.
- **Answering:** "I'll move a piece" lets the player try a move on the line
  board. If it is one of the lines, that line plays first. "Show me" skips the
  question. Neither is required.
- **Voice:** off by default; reads each sentence aloud with the browser's own
  voice (no cost).
- **The end:** a short closing card listing the stops' "remember" lines, then
  "Back to the review".
- **Not ready yet:** "Your coach is preparing this game. It is usually ready in a
  few minutes." The button stays visible.
- **Nothing to stop on:** "This game had no moment worth stopping for. You played
  what stronger players play." The board still plays through.

## 3. In scope (V1)

- **The engine behind it**, moved from the Round 2 probe into
  `backend/services/watch_session/`, with its truth rules kept:
  - natural moves = up to three Maia moves at the player's rating; stronger
    players = Maia at +400;
  - silence when the move played is the stronger players' move and costs little;
  - stop kinds: a natural move fails, the move played was not the stronger move
    and it cost, a good move sets a trap the natural reply falls into;
  - a "failing" move must leave the mover no longer clearly better;
  - a trap must win material or mate after the reply, and must not repeat the
    game;
  - the played line is told from the game, never from the engine;
  - a line is never cut mid-trade, and a sacrifice is cut before the sacrifice;
  - at most three stops per game, at least four plies apart, none before move 7.
- **The writer:** one model call per stop, no tools, the facts packet only,
  model Opus 5.5 (see open question 1). One retry with the failures listed;
  a second failure holds the stop.
- **The checks**, all of which must pass before a stop is shown:
  - `narrator_claim_verifier.verify_caption(strict_v2=True)` on every sentence
    and the remember line;
  - every move named is in the facts; no numbers outside move names;
  - the first beat is only a question, and it matches whose move it is;
  - **new: a framing check** that each line's "you" and "they" and its verdict
    (better, worse, level) match the facts. Round 2 showed this is the error the
    verifier cannot see.
- **The worker on Mohit's PC**, `backend/scripts/watch_session_worker.py`, on
  the why-queue pattern: claims rows from a prod `watch_queue` collection over
  ssh, runs Maia and Stockfish locally, writes `watch_sessions` (one row per
  game: stops, lines, beats, checks, status). Run every few minutes by Windows
  Task Scheduler.
- **What fills the queue:** pressing Watch on a game with no session, and the
  latest five analysed games of each flagged user.
- **The player on the review page:** the Watch mode above, on the one chessboard
  and the line board, phone first. Pause, replay a stop, skip to the next stop,
  close at any time.
- **Behind a per-user feature flag.** Mohit's account and coach-test first.
- **Analytics events:** watch started, stop reached, stop answered (moved a piece
  or tapped "Show me"), watch finished, closed early and at which stop.

## 4. Out of scope (V1)

- Writing scripts on the server. It waits for the new servers and an API key;
  the worker code is written so it can move there unchanged.
- Positional stops (plans, structure). Round 2 dropped 49 such candidates
  because nothing on the board can name them; they wait for the detector
  programme.
- Mate claims in lines that did not happen. The verifier refuses them today
  (13 of the 19 Round 2 holds), so those stops stay held until the verifier is
  fixed separately.
- Any count of players ("7 of 10 play this"). Maia at one rating is too loose
  for a number.
- A paid voice, video export or shareable clips.
- Saving "remember" lines to a notebook or the training plan.
- Academy coach views.

## 5. Success criteria

- **Truth, before the flag widens beyond Mohit and coach-test:** on 30 sessions
  generated by the worker from real games, Mohit and I read every shown sentence
  on the board. **Zero false sentences.** One false sentence means fixing the
  rule or the check that let it through, then re-reading.
- **Coverage, reported:** the share of games that get at least one stop (Round 2:
  44 of 50) and the share of stops held.
- **Speed:** with the PC on, a pressed Watch is ready within ten minutes.
- **Behaviour, after the flag widens, for two weeks:** of sessions started, the
  share that reach the last stop; of stops reached, the share where the player
  moved a piece before tapping "Show me".

## 6. Open questions

1. **Opus or Sonnet as the writer?**
   - *Why open:* Round 2 used Sonnet (2.5 cents a stop); 2 of 12 hand-read stops
     had a framing error. Round 1 used Opus and had none in 10, but on different
     games and rules.
   - *Unblocking step:* run Opus on the same 108 Round 2 stops (about $8), with
     the framing check, and hand-read the same 12.
   - **Measured 2026-12-03, same 108 stops:** Opus passed 94 (Sonnet 89); the
     second-model checker then flagged 1 Opus stop and 13 Sonnet stops, every
     one a real error on reading (mostly whose move it is). Opus cost about
     8 cents a stop against Sonnet's 2.6. **Answer: Opus writes.**
2. **How is the framing check built?**
   - *Why open:* "you" and "they" can be checked in code against each line's
     mover; the verdict wording needs either a word list or a second model call
     that reads facts and script.
   - *Unblocking step:* build both on the 108 stops and keep the one that catches
     the two known errors without new false alarms.
   - **Measured 2026-12-03:** the code check catches 1 of the 2 known errors
     ("not really free") and nothing wrong in Opus's scripts; the second-model
     checker (Sonnet, a different model from the writer) catches both, and all
     14 of its flags on the 183 passed scripts were real errors when read.
     About 2 cents a stop. **Answer: both run; either one failing holds the stop.**
3. **When the PC is off, is "preparing" acceptable for the test accounts?**
   - *Why open:* Mohit's call. Pre-generating the latest five games covers most
     presses.
4. **Watch beside Story and Coach notes, or as a button on the review page
   header?**
   - *Why open:* Mohit's call; the mockup shows it as a third tab.

## 7. Before any code

- ~~Mohit signs this document.~~ Signed 2026-12-03.
- ~~Open questions 1 and 2 are measured on the Round 2 stops.~~ Measured 2026-12-03 (section 6).
- Re-check that no open PR or branch touches `GameDecryptionV5.jsx`,
  `GameStoryPanel.jsx`, `LineBoardPanel.jsx`, `useLineBoard` or the chessboard
  component. (Checked 2026-12-03: only PR #1, a stale March bulk PR to `main`.)
- Confirm the per-user feature flag mechanism to reuse (`feature_flags` on the
  user, as for the assessment rollout).

## 8. The opening and traps (SIGNED 2026-12-04)

Mohit, 2026-12-04, after watching the first sessions: a coach also tells you the
opening, and points out the traps in it. This section adds that to Watch.

### 8.0 What already exists, measured on the 50 Round 2 games

| Source | What it gives | Measured |
|---|---|---|
| Lichess opening list (`data/lichess/lichess_openings.json`, 3,865 named positions, looked up by position so move-order tricks still match) | The opening's name from the moves alone, on every platform | **50 of 50** games named |
| Stored `opening_deviation` (the Lab review uses it) | "You were in the X; at move N the book move was Y" | **Not usable.** It matches only the player's own moves, so it named two Sicilian games "Scotch Game", and on 3 of its 6 departures the "book move" loses at depth 16 (one by about seven pawns). Filed as a separate defect; Watch does not read it |
| Departure from the named lines, worked out fresh: the first move whose position is not in the Lichess list while a named move existed | Where each side left the known moves, and the known moves it skipped | Left the named lines: player 20, opponent 18. **Teachable in 9 of 50 games** (the move cost a real share of a pawn at depth 16 and a named move was close to the engine's best) |
| Opening curriculum (`data/opening_curriculum.json`, 79 openings: summary, rules, plans) | The idea of the opening in words | Family found for **31 of 50** games. **Not safe to show yet:** one rule I read is wrong (the Petrov's "retreat to d6" is a pawn move, not a retreat), several texts have broken characters, and each is written to one side's player |
| Trap school (`data/trap_school.json`, 24 traps; Stockfish decided each winner, and players rated 1000–1800 really played each line) | The trap line, how to avoid it, the payoff | The game **reached** a trap position in **1 of 50** (opponent avoided it). One move away from setting one in 2 more. The game's opening **has** a trap in this set in **20 of 50** |
| Curriculum traps (13 openings) | Trigger positions | **Not verified,** and they trigger on generic positions (an "Englund trap" position after 1.d4 matched 17 games). Not used |
| Watch's own Trap stop | A good move sets a trap the natural reply falls into, found by Maia and the engine in the game itself | Already live |

**Decision: EXTEND Watch.** No new page.

### 8.1 What it is

Before the first stop, the coach names the opening. If either side left the
known moves in a way that mattered, that becomes a stop of its own: what the
usual moves were, what was played, and where each leads, played on the board.
If the game walked past a known trap, the coach stops there and shows it: who
could have set it, who fell in or who saw it. If the game's opening has a known
trap that the game never reached, the closing card shows it as "a trap to know
in this opening", with its line on the board.

### 8.2 What the player sees

Opening name and opening NOTE (as built, see 8.8). Real game 96f6017e, the player is
White. c3 cost half a pawn but both lines end about level, so it is a note, not a stop:
the board waits on it for a moment and goes on.

```
OPENING · Sicilian Defense: Open
  [moves 1–3 play]
┌ MOVE 4 · THE OPENING ─────────────────────────────────────┐   green arrow: Nxd4
│ Sicilian Defense: Open. A main move here is Nxd4.          │
│ You played c3.                                             │
└────────────────────────────────────────────────────────────┘
  [the game plays on]
```

An opening STOP needs a consequence on the board. Real game e4a2f0c1, the opponent's
5...Bf5 in the Panov; words as the writer wrote them and the checks passed them:

```
● STOP · move 5 · the opening
  What would you expect them to play?
  MAIN MOVE    This is the Caro-Kann Defense: Panov Attack. ... g6 ...
               it is about level.
  IN THE GAME  ... They played Nc6, and cxd5 took their pawn. They lost a pawn
               and got nothing back, so you are better here.
```

Known trap the game passed. Real game 10b77225 (Petrov's Defence). The opponent
avoided it; words built from the trap school entry, checked like every stop.

```
● STOP · move 3 · a known trap
  What would you expect them to play?

  THE TRAP (red arrow)
  This is the Petrov trap. If Black takes the pawn with Nxe4, Qe2 sets it up.
  After Nf6, Nc6+ is a discovered check, and Nxd8 takes the queen.

  IN THE GAME (blue arrow)
  Your opponent played d6 first, and the trap was gone.

  REMEMBER: In the Petrov, chase the knight with d6 before taking on e4.
```

Closing card, when the opening has a known trap the game never reached:

```
  A TRAP TO KNOW IN THE CARO-KANN
  Caro-Kann Smothered Mate  [ ▶ Show me the line ]
```

### 8.3 In scope

- **Opening name** from the Lichess list, shown at the start of every session.
- **Opening departure** for either side, when (a) the move left the named lines
  while a named move existed, (b) it cost at least half a pawn at depth 18, and (c)
  a named move is within about a third of a pawn of the engine's best. It is a full
  **stop** only when its consequence shows on the board (the played line ends in a
  worse verdict than the main move's, or the other side names a pattern in it);
  otherwise it is an **opening note** (8.8). Opening and known-trap stops are
  allowed before move 7. One opening-slot stop per game, **on top of** the three
  game stops; a game stop within four plies of it wins.
- **Known-trap stop** when the game reaches a trap-school position: the victim
  fell in, avoided it, or the setter was one move away and did not set it. The
  trap's line is the verified line; the words come from its entry.
- **"A trap to know in this opening"** on the closing card, from the trap school,
  for the game's opening family, with a button that plays its line.
- **The writer gets facts only:** the opening name, the named moves and where
  each leads, the played move, the trap line. It adds no opening knowledge of its
  own. Every check in section 3 still runs, plus one more: an opening or trap name
  must be the one in the facts.
- **Coverage report** on the next 50 games: games with an opening stop, a trap
  stop, a closing-card trap.

### 8.4 Out of scope

- **The idea of the opening in words** (the curriculum texts). It waits until
  those texts have a full read by Mohit or a strong player, broken characters are
  fixed, and each text says which side it speaks to. Until then the card shows
  the name only.
- Curriculum traps (unverified) and new traps (the Modern and Pirc have none).
- "You fell into a trap" found in the player's own games outside the trap school.
  That finder failed its gate (`docs/trap_lesson_from_games_scope.md`).
- Opening popularity ("most players here play...") and move counts: the Lichess
  explorer needs a token, and the no-numbers rule stands.
- Fixing the stored `opening_deviation` for the Lab review. Filed separately.

### 8.5 Success criteria

- **Truth:** the 30-session read in section 5 now covers the opening and trap
  stops too. Zero false sentences, and every opening and trap name checked by
  hand on the board.
- **Coverage, reported:** on Round 2, as built: opening name 50 of 50, opening note
  10 of 50, opening stop 1 of 50, known-trap stop 1 of 50, closing-card trap 11 of 50.
- **Behaviour:** taps on "Show me the line" for the closing-card trap, per
  session that shows one.

### 8.6 Open questions

1. **Should an opening stop replace a bigger middlegame stop when a game already
   has three?** **Answered 2026-12-04 (delegated):** neither. At 1000–1500 games are
   mostly lost to tactics, so a middlegame moment must never be pushed out; but the
   opening lesson is short, so it is an extra stop on top of the three.
2. **Is a half pawn the right bar for an opening stop?** **Answered 2026-12-04
   (delegated):** yes for finding the moment; all 9 Round 2 moments are standard
   opening lessons at this level. But a full stop also needs a visible consequence
   (8.8); the rest become notes.

### 8.7 Before any code

- ~~Mohit signs this section.~~ Signed 2026-12-04 (delegated).
- ~~Re-check open PRs and branches.~~ Checked 2026-12-04: only PR #1 (stale, March),
  and none of the 15 newest remote branches touch these files.

### 8.8 Build notes (2026-12-04)

- **Stop or note.** I wrote the 11 Round 2 opening departures with the real writer
  and checks. All read true, but 9 ended "both moves are about level": a stop like
  that teaches a 1000–1500 player nothing, and can teach that the main move does
  not matter. So a departure is a stop only when its consequence shows, and
  otherwise a note: the opening's name, a main move (green arrow) and the move
  played, from the facts alone. No model words and no verdict.
- **"A main move", never "the usual move".** The named lines say which moves are
  theory, not which are most played, so neither the writer nor the note may claim
  popularity.
- **The trap to know needs the same opening family**, not just shared first moves:
  sharing 1.e4 e5 2.Nf3 Nc6 alone offered an Italian trap to a Ponziani and a Scotch.
- **Code:** `backend/services/watch_session/opening.py`; the writer gets the opening
  and trap facts, a new code check (an opening or trap name must be in the facts)
  and a new checker kind (NAME); session schema 2 carries `opening`,
  `opening_note` and `trap_to_know`.

## 9. What the coach stops on (CHANGE to section 3, SIGNED 2026-12-04)

Raised by Mohit, 2026-12-04, on game 70d16650 at move 16: the coach showed Re1,
a move nobody played, only to say it loses a bishop. His rule: "if something bad
happens, you teach the good, if the good happened, why telling bad??" Then a
second ask, from Sindarov–Carlsen: explain the capture that **looks free but
loses**, the way commentators say "h7 is undefended, but if he takes it, the
queen comes to g7 and the bishop is trapped."

### 9.0 What exists today, measured on the 50 Round 2 games

- Of 104 current stops, only 16 are the viewer's own costly move. The rest are
  natural-but-bad moves nobody played, the opponent's moves, and traps that
  could have been set.
- The viewer's own costly moves: 159 in 44 of the 50 games.
- **Looks free but loses** (count run 2026-12-04, `probe_watch/poisoned_count.py`):
  a capture that wins material on the exchange, which Maia gives at least a 1 in 10
  chance at that level, and which Stockfish says leaves the taker worse by at
  least 1.5 pawns. 100 such captures in the 50 games, 45 of them tempting.
  **31 were correctly avoided** (the move played was within 0.6 of the best),
  in 19 of the 50 games: 13 by the viewer, 18 by the opponent.
- **The reason is in Stockfish's line** (Mohit, 2026-12-04: "the stockfish line
  can tell you why the move is bad"). Replaying the line on the board move by move
  (`probe_watch/line_reason.py`) and marking the first point where the taker is
  down at least two pawns, and still down after the next move (so a trade in
  progress never counts as a loss):
  - **16 of 31 show it within the opponent's first three moves.** 10 of those
    come with a named idea: mate (e.g. "hxg5? Qh7 is mate"), a fork, or a trapped
    piece ("Qxb2? Bc3 shuts the queen in"). The other 6 read plainly from the
    line: a pawn runs through to make a queen, or the reply takes a piece the
    capture left loose.
  - **4 more show it only four or five opponent moves deep** in a longer line.
    One is the poisoned b7 pawn in a Caro-Kann Panov (Qxb7 Nxd4, then Nc2+).
  - **11 never lose material in 16 moves of the line.** Stockfish's verdict there
    is about the king or the position, with no short story to tell.
  - A first check that looked only at the reply named 7. Reading the whole line
    is the method.

### 9.1 What it is

The coach stops for two reasons only. First, when **your** move cost you: it
shows what you played, then the good move. Second, when a capture **looked free
but would have lost**, and it was not taken: it asks why not, and shows the
reason on the board. It no longer shows bad moves that nobody played.

### 9.2 What the player sees

```
Move 19. Black's queen could take the pawn on b2. It looks free.
[board: dashed arrow Qxb2]
Coach:  Why didn't Black take on b2?
        [Show me]
[board: Qxb2, then Bc3, the queen's squares marked]
Coach:  After Qxb2, Bc3 shuts the queen in. She has no safe square,
        and Black has to give her up.
Remember: before grabbing a pawn with your queen, check she can get back out.
```

When it was the viewer who did not take, the question becomes praise: "You
didn't take on b2. Good:", then the same reason.

### 9.3 In scope (replaces the stop kinds in section 3)

- **No new machinery** (Mohit, 2026-12-04: "we already have mechanism to understand
  the board from the stockfish line and run LLM"). The line walker
  (`watch_session/lines.py` `walk`) already replays Stockfish's line, names each
  move the board provers call mate, fork, skewer or free piece, counts what each
  side loses and never cuts mid-trade; the writer and checks already word it. The
  "natural move fails" stop (`picker.py` `tempting_fails`, where the Re1 stop came
  from) is this stop already. The change is three filters on the picker:
  the failing move must be a capture that wins material on the spot; the loss
  must show within the opponent's first three moves; and the Maia bar for this
  kind is 1 in 10, not the current 15% (at 15% the trapped-queen example, Qxb2 at
  10%, is lost: 13 of the 16 would remain).

- **Your costly move:** the move played, then the good move. Same cost and
  "no longer clearly better" rules as section 3.
- **Looks free but loses, avoided:** either side. At most one per game: the most
  tempting one by Maia. The reason comes from Stockfish's line, replayed on the
  board: the loss (two pawns or more that stay lost, or mate) must show within
  the opponent's first three moves. The board says what happens at each move
  (what is taken, check, a fork, a trapped piece, a pawn making a queen, mate);
  the writer only words it, and the existing checks hold any claim the board
  does not show. No loss within three moves, no stop.
- **Silent** on every other good move.
- **Removed:** natural-but-bad moves nobody played (the Re1 kind), the
  opponent's costly moves, and "a trap you could have set".
- **Kept from section 8:** the opening note; a known trap you fell into (what to
  play instead); a known trap you could have set (the trap move). A trap you
  avoided gets no stop.
- **Budget:** three game stops, at least four plies apart. The looks-free stop
  takes one slot when it exists; the costliest own moves fill the rest.

### 9.4 Out of scope

- Captures that look free and really are free, but were missed. Those are
  already your costly moves.
- Looks-free moves that are not captures (an attack on a piece that fails).
  Measure later.
- Reasons deeper than the opponent's third move (4 of 31), and losses that are
  only Stockfish's opinion about the king or the position (11 of 31).

### 9.5 Success criteria

- In a blind read of 20 looks-free stops, at least 18 state a reason that is
  true on the board.
- No stop shows a move nobody played unless it is a looks-free capture.
- The finish rate of Watch does not drop compared with the current version.

### 9.6 Open questions

- **Opponent's avoided captures:** shown (18 of 31) or the viewer's only (13)?
  My recommendation is both, because the lesson is about the board, not the
  player.
- **The "trap to know" card at the end:** keep or drop? Still open from my last
  message.
- **Three opponent moves or five?** Three gives 16 of 31 stops a 1000-1500
  player can follow on the board; five adds 4, including the poisoned b7 pawn.
  My recommendation is three for V1.

### 9.7 Before any code

- ~~Mohit signs this section.~~ Signed 2026-12-04: "go ahead", after the three
  recommendations: both sides' avoided captures, the trap to know card stays,
  three opponent moves.
- ~~The deeper reason count has been run and reported.~~ Done 2026-12-04 (9.0).

### 9.8 Build notes (2026-12-04)

- **Built as signed:** the picker offers only the viewer's own costly move and one
  avoided looks-free capture per game. The old "natural move fails" and "trap
  you could have set" kinds and the trap screening are gone. New line boards:
  `looks_free` and `best`. Session schema 3.
- **The good move.** When the stronger players' move is itself the mistake, the
  stop shows the best move instead. On 70d16650 at move 45, Ne4 threw away a
  winning position, but stronger players would play it too, so the first build
  hid it.
- **The lines must show the lesson.** On 8d8b53b1 at move 18, Rf1 cost the
  position, but the opponent gave a rook back two moves later, so the game's
  line ended far better than the good line. A costly-move stop now needs the
  game's line to end clearly worse than the good line; a looks-free stop needs
  the capture's line to end clearly worse than the game's.
- **Mate claims are now checkable.** Watch never gave the strict verifier any mate
  evidence, so every mention of mate was held. Watch now builds the evidence from
  exact checkmates on the board, by the rules the verifier re-checks, and the
  writer uses its wording: "allows mate", "forces mate", "checkmate" only for
  the mating move.
- **On a looks-free stop** the facts call the capture "looks free", saying it is
  "not free" is allowed, a square a move lands on may be named ("the pawn on h2"),
  and the remember line is checked on the capture's line.
- **Result on Mohit's 9 games (dry run, final code):** 15 stops, all passing every
  check. 3 are looks-free: "Why didn't your opponent play Qxh2?" (it allows mate),
  "Why didn't you play Rxa5?" (Re1+ and Rxf2 win your knight), "Why didn't you
  play exd6?" (Qxe1 is mate). Two games have no stops: 70d16650 (c6 costs too
  little at depth; Ne4 is a repetition) and e173738a.
- **Known gap:** a move that matters only because it repeats the position. The
  quick screen reads the game history and sees the draw; the deeper check reads
  the position alone and does not. The writer has no "repetition" fact yet, so
  such a stop is dropped, not told wrongly.

### 9.8 Every mistake is taught (Mohit, 2026-12-08)

Mohit, on game 227b774d, where 15...Qxe7 (the d5 pawn falls to Nxd5, and exd5
loses the queen to Rxe7) was not a stop: "it should show up everything, that's
the plan, why only 3, a game that has most teaching should have most things to
teach, so it should teach everything please."

This replaces three rules of 9.3:

- **No budget.** Every costly move of the viewer is a stop, and every avoided
  looks-free capture whose loss shows early. No cap of three, no four-ply gap
  between game stops, no "one looks-free stop per game". (The four-ply gap stays
  only between the opening-slot stop and a game stop.)
- **A mistake the opponent did not punish is a stop.** Was dropped as "the
  game's line does not show the cost". The played line is then Stockfish's
  punishment, told as what could have happened, with the move the opponent
  really played, and labelled "What they could have played", never "In the game".
- **A mistake with no capture, check or fork in its lines is a stop.** Was
  dropped as "nothing the board can name". The words say only which move was
  better and who is better at the end of each line, as the facts say.

Unchanged: a move is a stop only when its cost survives the deeper check (a
move the deeper check does not call a mistake is still dropped), the "still
clearly better" and "nothing at stake" rules, and every writer check.
227b774d before this: 7 costly moves found, 2 shown.

### 9.9 Both sides, and the capture that gets a bigger piece trapped (Mohit, 2026-12-09)

Mohit, after games 3e443f97 and 5ae61126 had no stops although the opponent blundered
in both (9.d3 lost about four and a half pawns; 15...Qd7 allowed mate): "coach should
watch all the mistake and blunders both sides". And: "when there is a line in next 2
to 3 moves which does a capture but is not winning, for example, you take up a piece
but it traps your bigger piece, is a line to teach, so coach should talk about that
too even if players have not played it."

This replaces two rules of 9.3:

- **The opponent's costly moves are stops**, by the same rules as the viewer's (the
  cost survives the deeper check, the "still clearly better" and "nothing at stake"
  rules). The lesson is still for the viewer: what the opponent played, the move they
  should have played, and, from the played line, how the viewer took the chance. When
  the viewer did not take it, the played line is the punishment the viewer missed,
  labelled "What you could have played" (the viewer's own unpunished mistake keeps
  "What they could have played").
- **A trapped piece counts as the loss.** A looks-free capture is a stop when, within
  the opponent's first three replies, the line loses two pawns or more, mates, or
  **traps one of the taker's pieces worth more than what the taker has won by then**.
  The trap is the existing board rule (`board_concepts.enemy_trapped_pieces`, measured
  on Lichess trappedPiece puzzles), and it is named only when Stockfish's line goes on
  to win that piece (e61fceff move 8: the rule called a queen trapped, and the next
  move took a pawn and got her out). The writer says which piece is trapped and that
  it has no safe square.

Measured on 10 of the test user's games (picker only, 2026-12-09): 83 stops, 43 of them
on the opponent's moves; 3e443f97 and 5ae61126 go from 0 stops to 2 each. Dry run with
the writer on e61fceff: 9 stops (was 4), all 9 pass every check. Session schema 5.

### 9.10 Any capture whose line is bad for the taker (Mohit, 2026-12-09)

Mohit: "trapped piece, it should actually teach the line where there is a capture from
any Stockfish point of view but the line is bad for who captures."

This replaces which captures 9.9 tries. Was: only a capture Maia gave at least 10% at the
player's rating, and only one that won at least a pawn on the exchange. Now:

- **Every capture on the board is tried**, natural to Maia or not, as long as it does not
  lose material on the exchange (a capture that loses material at once, such as a queen
  taking a defended pawn, shows its loss on the board already and is left out).
- **Stockfish decides** whether it is bad for the taker, by the rules 9.9 kept: it costs
  at least 150 and the taker is no longer clearly better, the loss (material, mate or a
  trapped piece) shows within the opponent's first three replies, the game's move was
  good, and the capture's line ends clearly worse than the game's. Both sides. One
  capture per position: the most natural, then the costliest.
- **Words:** a capture that wins material at once is told as looking free; an even trade
  is told as looking like a fair trade, never as free. The stop is labelled "Why not
  take?" and its line "The capture".

Measured on the 9 test games (picker only, 2026-12-09): 34 captures cost the taker at the
screen; 12 become stops (was 3), 9 of them new. 21 are dropped because the loss does not
show within the opponent's first three replies (the "next 2 to 3 moves" of 9.9); 1 because
the verdict did not survive the deeper check. Dry run with the writer on 5ae61126: 4 stops,
all pass every check; the new one is 11...Nxd5, an even trade that loses the queen to
Bxd8. Session schema 6.

## 10. The Watch page: every game, with its time (Mohit, 2026-12-09)

Mohit: "i need an option to see games watch with coach directly on site with ETA".
Before this, Watch opened only from inside one game's review page, and the time left
showed only after pressing.

- **Where:** `/watch`, linked as "Watch with coach" in the menu, only for accounts with
  Watch switched on (the same per-user flag as the button).
- **What each game shows:** opponent, result, date, time control, opening, and one line:
  - ready: "N moments to watch", button Watch;
  - nothing to stop for: "No mistakes to stop for";
  - not made yet: "Ready in about N minutes" (or "under a minute"), button Watch;
  - being made: the time left and a bar, updated every few seconds;
  - made under older stop rules: "Made with the old rules", button "Remake and watch";
  - the PC worker off: an amber note that games wait in line until it is back.
- **The time** before a press comes from the same parts as the time after it
  (`progress.predict`): the worker's next look, the builds ahead, then this game's moves
  at the measured seconds per position, plus the measured time to write.
- **Old sessions are remade on a press:** a session whose schema is older than the
  current one shows as "Made with the old rules"; pressing it queues a rebuild, and the
  old one stays watchable until the new one lands.
- The button opens the same Watch screen as the review page.

## 11. The board moves when the voice names the move (Mohit, 2026-12-09)

Mohit: "the coach voice and the moves on the board are not going in sync ... when coach
says Bxe6, the move is already done way back, because of animation speed. I want it to be
put exact timed."

Was: the voice read the whole beat while the board played the beat's moves on its own
clock, one every 0.75 s, so the board finished long before the voice reached the moves.

Now, with the voice on:

- Each beat is spoken in pieces cut just before every move the board plays, and a move
  lands the moment the voice starts saying it ("knight takes on d5"). Nothing moves before
  the voice names it.
- A move the words skip lands together with the next move they name; moves after the last
  one named play on the old clock once the voice finishes. Moves named that are not on the
  board's line (another line, a square) move nothing.
- If the voice does not start within 2.5 seconds (no voice on the device), the board falls
  back to the old clock. Voice off: the old clock, unchanged.

## 12. The player's own move is where the coach starts (Mohit, 2026-12-09)

Mohit: "it asks me what do you play here; when I play my move, it doesn't give me
anything on that, that should be the starting point if I click that option."

Was: after the player moved a piece, the coach said one line only if the move was one of
its own lines ("That is what was played in the game"), else "Let's see what the coach
looked at", and went straight on to its own lines.

Now:

- The move goes to Stockfish (`POST /api/coach/watch/{game_id}/try`, depth 16 on the
  server, a few seconds). The coach answers first: how good the move is (the best move,
  a good move, playable but the better move is named, or a mistake with the better move
  named, or "still keeps you better"), whether it is one of the stop's lines, then the
  line that follows it, one sentence per move, saying what each move takes, a fork, a
  trapped piece or mate, and who is better at the end of the line.
- The board plays that line as the voice says each move (section 11), labelled "Your
  move". Then "Now the coach's lines" goes on to the stop as before.
- The words are built from the engine's line and the board walker's facts only, no model,
  so nothing in them can be made up. When the guess is the opponent's move, it says "for
  them". If Stockfish cannot answer, the coach goes on to its lines as before.

## 13. Arrows for every move the coach talks about (Mohit, 2026-12-09)

Mohit: "c3 and d5 could have been with arrows ... this watch with coach is all about
making visualisation easier and better for students"; and the mate in e61fceff move 13.

Was: one arrow, for the next move of the line only.

Now, on every line the board plays (the coach's beats and the player's own move):

- Each move of the beat has an arrow, numbered 1, 2, 3 in order when there is more than
  one. The side that plays the line's first move gets the line's colour; the other side's
  replies are grey.
- When the position on the board is check or mate, a red arrow runs from each checking
  piece to the king.

## 14. A Stockfish evaluation bar beside the board (Mohit, 2026-12-09)

Mohit: "I would want a Stockfish evaluation bar at the side too."

- The review page's evaluation bar (`components/EvalBar.jsx`) stands to the left of the
  Watch board, flipped with the board so the player's side is at the bottom.
- It reads whatever the board shows: the game as it plays, each line the coach plays,
  and the player's own move and its line. Stockfish 17.1 runs in the browser (the line
  board's engine, `hooks/useBrowserEngine.js`), about 0.4 s per position; only the
  newest position is searched, so the bar keeps up with the game playing.
- Checkmate on the board fills the bar for the side that mated and reads "#". Where the
  browser cannot run the engine, the bar is not shown.

## 15. Why each move of a line is played (Mohit, 2026-12-09)

Mohit, on 48317aec move 12: "it just tells the line, but coach commentary should also tell
why the line suggests something ... c3, it suggests a6, their best move, but what a6
achieves for them, that kind of relative why in commentary would make it really exclusive."

Was: a line was read as its moves, plus what they took and any named tactic.

Now every move of a line can carry one reason, proved on the board before and after the
move (`services/watch_session/purpose.py`). In order, the first that holds:

1. It threatens mate: the moved piece mates next move, or the move opened the mating line.
2. It attacks a piece that cannot just stay (attacked by something cheaper, or unguarded),
   while the moved piece is safe. When another piece does the attacking, it says the piece
   "can now be taken".
3. It gives check.
4. It pins a piece to the king, or to a bigger or unguarded piece behind it.
5. It moves a piece away before a next move the other side got ready can hit it, or out
   of an attack.
6. It protects, blocks the attack on, or frees from attack one of its own pieces.
7. It gets ready for a next move that would hit a piece that cannot stay, and that next
   move was not already safe. Said only when the line answers it: the piece is moved away
   later, or the next move is played.
8. Castling (king safe), a rook to an open file, a knight or bishop's first move.

A move with none of these gets no reason. Nothing is guessed.

The example, as the player's own move card now reads it: "You play c3, blocking the attack
on your pawn on b2. Your opponent answers a6, getting ready to push the pawn to b5, where
it would attack your bishop on c4. Then you play Qd2. Then your opponent plays Bg4,
bringing their bishop into the game. Then you play Be2, moving your bishop away before the
pawn comes to b5 and hits it. Then your opponent plays Re8."

- The move card (section 12) adds the reason after each move it names, unless a tactic
  is already named there.
- The coach's lines get the reasons as facts ("why moves in this line are played") and
  say a move's reason with the move. The checker counts a reason written there as a fact.
- A next move a reason looks ahead to is said as a piece going to a square ("push the
  pawn to b5"), never as a move name, so the voice never moves the board early
  (section 11). Squares named in the reasons are allowed in the words.
- In the coach's lines a piece keeps its square only when it stands there at the stop
  ("your bishop"), because the square checks read the stop position.
- Known gap: a mate threat is said on the move card only. The coach's lines leave it out,
  because the mate check holds any mate word a line's own mate does not back.
- Sessions are rebuilt at schema 7.

## 16. Model games for an opening objective (T1 section 8, Mohit, 2026-12-09)

Mohit's brief: "Select instructive model-game moments relevant to the opening and the
student's learning objective. Explain how the opening leads to a particular middlegame
plan. Do not simply recommend famous games without explaining their relevance. Reuse
existing Watch With Coach functionality and approved game sources."

### Existing surfaces (checked 2026-12-09)
- Watch builds sessions only from the student's own games (`games` rows), and stops only
  on costly moves and captures that look free (sections 9, 9.10).
- The repo has no stored model-game moves. "Famous games" are name strings only
  (`opening_teaching_db.py` famous_games, `structure_plan_database.py`,
  `opening_mastery.py` model_games=[]).
- `structure_plan_database.py` has hand-written plans for about six structures (IQP,
  French Advance, Scheveningen, King's Indian, Carlsbad, rook endings). The Philidor and
  most of the students' openings are not among them, and the text is unverified.
- The Lichess masters database (explorer.lichess.ovh/masters) is already called by
  `backend/lichess_opening_service.py`. It answers without a token (checked 2026-12-09)
  and returns master games with full PGNs for any position.

### What it is
From an opening objective (e9's `/api/openings/coach` recommendation), the student opens a
Watch session on one master game that reached their teaching position and played the move
they are learning. The coach stops where it matters: first at the teaching position
("What would you play here?", with the move card from section 12), then where the plan
of that opening shows in the middlegame. It says why this game is relevant to the
student, from the objective's own words.

### What the user sees
    WATCH WITH COACH · Model game · Philidor Defence
    Why this game: your Philidor games turn on one decision at move 4.
    [board]  Stop 1: What would you play here?   (the student's own move, then ...exd4)
             Stop 2: Black has castled and the pieces are out. Now the pawns go to b5
                     and a5, attacking the knight on c3 and the king behind it.
             Stop 3: ...

### How it works
- Launch: e9 fills `recommendation.practice.watch_with_coach` with
  `{available, reason, href: "/watch/model?fen=&move=&color=&objective="}` (proposed to e9
  2026-12-09; not yet agreed).
- Source: the masters database's top games for the position after the move, preferring a
  game the learning side did not lose, at classical or rapid speed.
- Plan moments: the middlegame moves of the learning side that the board proves matter
  (section 15 reasons: pawn breaks that attack a pawn, pieces reaching attacking squares,
  castling sides), at most three stops. The writer tells them only from those facts.
- Built once per (position, move) and shared by every student.

### Decisions (2026-12-09)
1. Source: the Lichess masters database is approved (Mohit, relayed by the coordinator).
2. Launch contract with e9: agreed. e9 asks
   `GET /api/coach/watch/model/availability?fen=&move=&color=` and gets `{available, reason}`;
   when available, the lesson links to `/watch/model?fen=&move=&color=` (optional `back=`).
3. Where it is built: in the backend, on the first ask, in seconds. No PC worker, no Maia,
   no writer model: every sentence comes from the board (section 15 reasons), so a model
   game costs nothing per student and is shared by all.

### As built (branch claude/watch-model-games, not deployed)
- `services/watch_session/model_game.py`: picks the game and builds the public session.
  - Among the masters database's top games through the teaching position after the lesson
    move: never one the learning side lost, never blitz or bullet; a classical win is
    taken first. The game must play on at least 24 more plies.
  - Stop 1 is the lesson move ("What would you play here?", then "Dubov played exd4,
    taking White's pawn." and the next moves with their reasons).
  - At most two more stops in the 40 plies after it, at least 6 plies apart: pawn breaks
    and pawn storms toward the king's side, then trades or moves with a proved reason.
  - The plan ("The plan in this game: after exd4, Black castled short, and then pushed
    the kingside pawns to h5, h4 toward White's king, which had castled short.") is said
    once, as the last stop's Remember, and again on the end card with who won.
- Routes (`routes/coach_watch.py`), open to every signed-in student:
  `GET /coach/watch/model/availability`, `GET /coach/watch/model`, and the try-a-move route
  for `model:` ids. Cached in the `watch_model_sessions` collection; a position with no
  fitting game is asked again after a week; a source failure caches nothing.
- Page: `/watch/model` (`pages/WatchModel.jsx`) opens the same Watch player. The top bar
  names the game ("Carlsen vs Dubov, Lindores Abbey Prelim 2020"), the line chip says
  "In the master game", the stop chip says "A master game", the button says "Back to the
  lesson".
- Checked 2026-12-09 on a local build with the real Philidor session from the live
  source, phone and desktop: all three stops, the end card, the no-game card; no sideways
  scroll.

### Not built yet
- "Why this game" from the objective's own words (the mockup above): the page has no
  objective text to show until e9 passes it.
- The capture tray still says "You took / They took" in a master game.

## 17. Watch open to every student (2026-12-09)

Mohit, 2026-12-09: no per-user gates. The coordinator set the bounds on what it costs.

- Every signed-in student has Watch: the menu link, the button on a game's review, the
  /watch page and a press. The `watch_with_coach` flag is no longer read.
- The worker builds a student's latest five analysed games by itself only if the student
  was active in the last 7 days: a game of theirs was imported, or they logged in. On prod
  on 2026-12-09 that was 31 of 146 students (30 by an imported game, 2 by a login).
- Those automatic builds stop for the day once they have cost $40 (`WATCH_DAILY_CAP_USD`;
  about $0.23-0.62 a game, so roughly 65-170 games a day). The rest wait for the next day.
- A game a student presses is always built, first, and never counts against the cap.
- The spend log: `watch_spend`, one row per day (UTC), with `latest_usd`, `latest_games`,
  `pressed_usd`, `pressed_games`. A game is counted once, when its queue row is finished.
- The worker log says, at each pass that queues or claims, how many students are active
  and what automatic builds have cost today against the cap.

## 18. The board plays what the coach says (Mohit, 2026-12-10)

Mohit, on 93caa134 move 11: the coach said "suppose you answered with g3 ... Nxf4 would
take it" and nothing moved; f6-h5 stayed lit from the sentence before.

Was: the writer gave each beat a line and a number of moves, beside the words, and nothing
compared them with the words. A wrong pair passed every check and the board stayed still.

Now, when a lesson is opened (`services/watch_session/board_steps.py`), so saved lessons
need no rewriting:

- Every move a beat names is found in the stop's own lines, replayed by the rules, and
  played when it is named, one at a time, the moves in between included. Going to another
  line takes the board back to what the two lines share first.
- A move named as not played ("instead of Nxe5", "why didn't you play Qxb2") stays off the
  board.
- A named move that is not legal there, is in none of the lines, or could mean two
  different things hides the stop. The count, the dots and the closing card follow what is
  shown. Each hidden stop is logged once (`watch_stop_dropped`).
- "You played X" and "they played X" mean the line that really happened, when X could mean
  more than one. "If you played X" does not.
- A game whose stops are all hidden says so ("no_lesson"), never "no mistakes to stop for".
- With the voice off, the words come out at reading speed and wait for their moves; with it
  on, the voice leads, as in section 11. This replaces section 11's rule that a named move
  off the board's line moves nothing.
- The marks of the last move clear when the board goes back.

## 19. What the coach may call missed, and what it may call a mistake (2026-12-10)

Two faults in a live lesson, fixed for new lessons. Saved lessons keep their words: the
session schema is not raised.

**"Missed" is checked.** A stop on a move that was not punished shows Stockfish's
punishment, and the coach said the other side "missed this" whatever they had played. Now
the game's own moves are compared with that line, up to the first move that differs
(saved as `game_line_san`):

- The other side left the line: they missed it only if Stockfish says the move they
  really played gave back a clear amount (the 150 bar of section 3). If not, the coach
  does not say they missed anything.
- The player of the costly move left it first: the other side did punish it, and the
  facts say so.
- The game played the whole line: it is told as the real game.

**A mistake comes with its reason.** A move is called a mistake, a blunder, an error or a
bad move only when its lines prove a reason: it loses material in the end, it allows mate,
it allows a fork, a skewer or a trapped piece and does not come out ahead, or the better
move wins more or has its own fork, skewer, free piece or mate (one the played line does
not have too). "Who is better at the end" is not a reason. A code check holds a script
that says "mistake" with no reason proved, or that never says the reason.

**What is dropped.** A punishment that was never played and shows no such reason is no
longer a stop. A costly move whose own game line is shown stays a stop, quiet or not
(Mohit, 2026-12-08); the coach says only which move was stronger.

## 20. Each stop is shown as it is written (2026-12-20)

Was: the student waited until every stop of the game was written. Now the game starts as soon
as the engine part is done, and each stop is shown when its words are ready.

- The board plays to the first stop and waits there until it is written: "Your coach is getting
  this stop ready." It goes on by itself when the stop arrives. A stop held back is passed over.
- "Stop 1 of 3" is said only when the whole lesson is written; before that it is "Stop 1".
- A move can be tried at a stop already shown while the later ones are being written.
- If the rest cannot be written, the game plays on with the stops there are, and the last card
  says the later ones could not be finished. With none written, the card says the game could not
  be prepared. It never says the game had no moment.
- The stops so far are kept on the game's `watch_queue` row (`part`) only while it is being
  built. There is no new collection, and nothing is read ahead: a game is still built only when
  a student asks for it.
- The pieces taken are counted from the start of the game at a stop too, not from the stop.

## 21. The move that was the only move (Mohit, 2026-12-25)

Mohit, 2026-12-25, on two positions he sent: "the tactic part, where it tells you executed
or missed a tactic and take us through that line? and then the only move part to defend for
the opponent and why???"

The first half is built (sections 9 and 15): `good_find` praises a move the natural move at
the student's own rating fails to find, `played_vs_stronger` shows a move that cost, and both
walk their lines naming mate, fork, skewer, free piece, trapped piece and promotion. The
second half does not exist. Measured 2026-12-25: `only_move`, "only move", "forced move" and
`best_is_only_move` appear nowhere in `services/watch_session/` or `scripts/watch_session_worker.py`.

### What it is

Some positions have one move and no other. The coach should say so, because "this was the
only move" is a different lesson from "this move was best". It tells the student the position
was sharp, and that finding it was not luck.

### The rule

- A stop may call a move **the only move** when Watch's own engine says so at line depth: the
  best move holds, and every other legal move loses by at least the fail bar. Not the stored
  `best_is_only_move` flag from `analysis_worker.py` — Watch runs its own engine and judges at
  its own depth, so the two must never disagree on screen.
- It works both ways. The student found it: praise, and say it was the only one. The student
  missed it: the stop shows what the only move was, and what every other move ran into.
- **The reason is never invented.** It comes from walking a natural alternative and letting the
  board provers name what happens there. On Mohit's second position, 1...Rg6 2.Re8 is mate, and
  `mate_in_one_moves` already names it. The words say "and then Re8 is mate", not "the back rank
  was weak".
- "Only move" is a fact Watch supplies to the writer. Luna may not write the word unless the
  fact is set, the same way mate words need mate evidence. A code check holds a script that
  says only-move without it.

### What is NOT built, and why

A standing "your king has no air" detector is **not** part of this. `back_rank_weakness()`
already exists at `services/board_concepts.py:227` and its docstring promises exactly those
words, but it was run on both of Mohit's positions on 2026-12-25 and got both wrong:

- Position 2 (`6k1/1R4pp/p4r2/8/P2r4/7P/5PP1/4R1K1 b - - 0 1`), where the back rank is the
  whole point and Rg6 is mate in one: returns `None`.
- Position 1 (`4r1k1/1p3ppp/1qn2n2/p2p1b2/3P4/PP3PP1/1B4BP/R2Q1NK1 b - - 1 1`), where the back
  rank is not the point at all: it fires, `pawns_blocking: 3`, `exploitable: False`.

The cause: it counts only the king's own pawns as blockers and never asks whether an empty
escape square is attacked. In position 2, f7 is empty and covered by the rook on b7.

A prototype that also required escape squares to be unattacked still fired nowhere, because the
king on g8 really can step to f8. Position 2 is mate only because a rook landing on e8 gives
check and covers f8 in the same move, while the rook on f6 was the one piece that could block
there. **So "no air" is not a standing property of a position and must not be sold as one.**
Watch therefore uses `back_rank_weakness` only when `exploitable` is true, and never as a
reason on its own.

### Measured on the two positions (2026-12-25, depth 22-24)

- Position 1: no only move. The top two moves are 7cp apart (a4 and Bc2). Bc2 is a real tactic
  and worth saying so — it offers an undefended bishop, and 2.Qxc2 Nxd4 3.Bxd4 Qxd4+ 4.Qf2 Qxa1
  wins the rook (+5.1) — but it is not the only move, so section 21 does not fire there.
- Position 2: h6 holds at level. **Corrected 2026-12-25, same day:** the first reading here said
  "the next best move is 1.95 worse, an only move by any bar". That was wrong. It came from ten
  moves picked by hand, and Rd8 was not among them. A real two-move search puts Rd8 second at
  about -1.5, h5 third at -2.0. Rg6 is still mate in one.

### The bar is not stable, so a fixed bar must not ship (2026-12-25)

Measured on position 2, best versus second best, at four depths:

| depth | best | second | gap |
|---|---|---|---|
| 14 | h6 | Rd8 -154 | 144 |
| 18 (Watch's LINE_DEPTH) | h6 | Rd8 -121 | **115** |
| 22 | h6 | Rd8 -160 | 160 |
| 24 | h6 | Rd8 -157 | 157 |

At Watch's own depth the gap is 115, under the 150 bar: **the feature as first written would not
fire on the very position Mohit gave as the example.** Deeper, it fires. A claim that flips
between 18 and 22 ply is not a claim a coach may make.

So the rule changes before any of it ships:

- "Only move" is never decided by one search. The verdict must hold at Watch's depth **and** at
  a deeper one; if the two disagree, the coach says nothing about "only".
- The bar for "only" is not the 150 fail bar after all. 150 is the bar for "this move failed",
  which is a different question from "nothing else held". A move 1.5 pawns worse in a rook
  endgame is worse, not refuted.
- **Position 2 is therefore not an only-move position.** What is true about it is narrower and
  still worth teaching: most natural moves lose, and one of them (Rg6) is mate in one. That is a
  section 9 `good_find` with a mate in the alternative line, which Watch can already do today.

Open: whether "only move" survives as its own idea at all, or whether the honest version is
"every natural move here loses" - which is what the student actually needs to hear, and which
the existing machinery already proves. Needs a count over real games before more code.

### Counted on real games (2026-12-27) - FILED, NOT BUILT

The open question above ("needs a count over real games before more code") has been answered.
Script `chessguru_tasks/TIME_CONTEXT/onlymove_s01.py`, log `logs/onlymove_s01_run1.log`.
One student's 40 games (S01 of the local cohort copy), 1,210 distinct positions, every one
scored at **both** depth 14 and depth 18, bars 150/200/300. 1,090 were not already lost.

| bar | fires at d14 | fires at d18 | same at both | flipped between depths |
|-----|--------------|--------------|--------------|------------------------|
| 150 | 167 (15.3%)  | 167 (15.3%)  | 146 (13.4%)  | 42 of 188 (22.3%)      |
| 200 | 129 (11.8%)  | 136 (12.5%)  | 115 (10.6%)  | 35 (3.2% of positions) |
| 300 |  75 ( 6.9%)  |  82 ( 7.5%)  |  70 ( 6.4%)  | 17 (1.6% of positions) |

**Caveat, stated because it limits every number above:** the run used the cheap test of the
third open question below - `multipv=2`, the best move and the best alternative only - not a
scan of every legal move (`onlymove_s01.py:71`). So these are counts of "the second-best move
is far worse", which is what would ship, but they have still not been checked against a full
scan. That open question stays open.

Two things this settles:

1. **The two-depth rule above is not free.** At the 150 bar, 42 of the 188 positions that one
   depth or the other calls "only" are not called that by both - 22.3%. The rule discards a
   fifth of the candidates. That is the right price to pay, but it must be paid knowingly.
2. **The student mostly finds these.** Of the 146 stable only-move positions at bar 150, S01
   played the only move in 96 and was graded brilliant in 13. He erred in 29 (19.9%): 20
   blunders, 9 mistakes. So roughly 0.7 teachable only-move misses per game.

**Decision (2026-12-27): filed, not built.** Two reasons, and engine cost is not one of them -
Mohit's 2026-11-12 rule is that performance is not a design constraint. The reasons are that
the surface is small, and that the 96-of-146 finding rate is the interesting half of this and
would be a *strength* claim ("you find the only move when there is one"), which under the
cohort-compare rule cannot be said from one student. Counting the other ten is the unblocking
step; it has not been run.

### Two only-move signals already exist (checked 2026-12-27) - one must become the source

Before any of this is wired, note that the repo already answers "is this the only move?" twice,
and this module would be a third. All three were read, not assumed:

| | bar | depth | lines | computed when | one legal move | already lost |
|---|---|---|---|---|---|---|
| `best_is_only_move`<br>`stockfish_service.py:1463` | 150 (`ONLY_MOVE_CP`) | 18 (`PUNISHMENT_DEPTH`) | 3 | **only inside `if is_bad_move:`** - inaccuracy, mistake, blunder | True | not guarded |
| `mpv_only_move`<br>`multipv_pass.py:153` | **100** | **12** | 5 | every scored position in the difficulty pass | True (`second = best - CLAMP`) | not guarded |
| `only_move.py:the_only_move` | 150, swept | **14 and 18, must agree** | 2 | any position | **None** - forced is not a find | `cp <= -500` -> None |

**How this module relates to them: the same test as the stored flag, made stricter.** Same 150
bar, same deeper depth - an earlier note in `only_move.py` claiming it was "judged at another
depth" was written without reading it and has been corrected. The real differences are the
two-depth agreement, excluding forced moves, and excluding already-lost positions.
`mpv_only_move` is a genuinely third and looser definition (100cp at depth 12).

**The consequence that matters most**, and the reason the stored flag cannot simply be reused:
`best_is_only_move` is computed only for bad moves. It is absent exactly where the student
played the only move correctly - which is the 96 of 146 above, the strengths evidence. A
strengths claim cannot be built on it at all without moving that computation.

If any of this ships, one definition becomes the single source and the others call it
(`/single-source-of-truth`). Not done; no code written for it.

### Open questions

- **The bar.** How much worse must the second-best move be before "only" is honest? Proposal:
  the 150 fail bar of section 3, locked on a sample of real games, not picked. `/lock-via-data`.
  Counted above: 150 fires on 13.4% of live positions, 300 on 6.4%. Not yet locked.
- Does an only-move stop fire for the opponent's side too (section 9.9, both sides)?
- Every-legal-move scoring is the multi-line search that is expensive. Cheaper test: score the
  best move and the best alternative only, and call it "only" when the gap clears the bar.
  Needs checking against a full scan on a sample before it ships.

### Before any code

- Merge `origin/working-code` first. Another lane changed the Watch picker on 2026-12-25
  (`picker.py` +94/-5, `lines.py` +21: 73a0f477e, a6dee356b, 810cc7339). No overlap with
  only-move, but the picker must be current before it is touched.
- The bar locked on real games.
