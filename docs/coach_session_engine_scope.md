# Watch the game with the coach — scope

**Status:** SIGNED by Mohit, 2026-12-03 ("go ahead" on version 3). Version 3, 2026-12-03. Replaces the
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
