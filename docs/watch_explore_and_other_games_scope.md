# Watch with Coach: try your own idea anywhere, and see another game with the same idea — scope

Status: DRAFT, awaiting Mohit's sign-off. No code until signed.

Asked for by Mohit, 2026-12-21: "player can try his own stuffs and it understands all
that" and, on "Show me another game with this idea": "why not, we do tag our games,
right?" Then "go ahead" on one scope for both.

## 0. Existing surfaces audit

Checked in the code that release-163 carries, 2026-12-21.

**What already touches this need**

1. **Watch, trying a move at a stop** (`routes/coach_watch.py` `/try`,
   `services/watch_session/try_move.py`). At a coach's stop the student moves a piece; the
   engine plays the line after it and the move is graded best / good / playable / mistake,
   with a hint and one more try. **It works only at a stop:** the route answers "No stop at
   this move" anywhere else, and the board takes a move only while the student is
   answering a stop (`WatchWithCoach.jsx`, `movableColor={answering ? ... : null}`).
2. **Game review, "play any line"** (`docs/play_any_line_scope.md`, signed 2026-11-18;
   `routes/line_board.py`, `services/line_board.py`, `components/review/LineBoardPanel.jsx`).
   On the review board the student can move any piece from any position of the game, the
   coach answers each move with the engine's reply, and the words come from board facts.
   **This is most of "try your idea anywhere" — on the review page, not in Watch.**
3. **Game tags** (`services/game_tags.py`, collection `game_tag_index`). Written for every
   analysed game by `analysis_worker.py`. Each tag carries the move numbers behind it, so a
   lesson can open the exact position. Tags include missed fork, missed pin, missed
   skewer, missed mate, left a piece hanging, found the critical move, reached a rook /
   pawn / queen / minor-piece endgame. **Today only the reviewer tools read them**
   (`routes/reviewer.py`, `routes/training_advanced.py`). No student surface uses them.
   On the 462 local cohort games: missed mate 88 games, found the critical move 88,
   rook endgame 45, missed pin 20, hung a piece 19, missed skewer 16, pawn endgame 15,
   missed fork 10.
4. **Watch already knows each stop's idea** (`picker.stop_ideas`): mate in one, fork,
   skewer, free piece, trapped piece — proved on the stop's own lines — and already uses
   coach memory to order stops by them (`picker.teach_once`).
5. **Model games** (scope section 16 of `coach_session_engine_scope.md`) show a master game
   for an opening. They are found by opening position, not by idea.
6. **Similar moments** (`services/similar_moments.py`, `docs/similar_moments_scope.md`).
   After analysis, every move is checked for a landing-square danger (a tempting move that
   puts a piece where it can be won). Sound moves made while such a danger was there are
   stored by kind, from public Lichess / Chess.com games only (never coach games, never an
   academy child). A student's own landing-square mistake is matched to a stronger
   player's sound handling of the same kind. Mohit decided no consent rule: the games are
   public. **This already does "another game with this idea" for one idea, piece safety,
   from other players' public games.** Read by `routes/training.py`; not checked whether a
   student sees it today.
7. **"Your idea, and why it doesn't work"** (`docs/watch_why_your_idea_fails_scope.md`,
   unsigned draft) explains why the move the student PLAYED failed. Different need; no
   overlap with this one.

**Overlap:** the engine reply, the grading and the words for a tried move exist twice
(Watch stops and review lines). The tags and the stop ideas both exist. **Real gaps:**
Watch's board is locked between stops, and nothing joins a stop's idea to the student's
other games.

**Decision: EXTEND Watch.** Reuse the review page's play-any-line inside Watch, and join
the stop's idea to the game tags. No new page, no new store, no new detector.

## 1. What it is

While watching a game with the coach, the student can pause at any move, not only at the
coach's stops, and play their own idea on the board. The coach answers each move with the
reply the engine would play and says in a sentence what happened. One button takes them
back to the game where they left it.

When a stop teaches an idea — a fork, a skewer, a mate, a free piece, a trapped piece — and
the student has met the same idea in another of their own games, the coach offers it:
"You had the same chance against another opponent. Want to see it?" It opens that game at
that exact move.

## 2. What the user sees

**A. Pause and try (any move)**

```
┌──────────────────────────────────────────────────────────────┐
│  Move 17 · Bd3                                   [ ⏸ Paused ] │
│                                                              │
│  [board: the game position, your pieces can move]            │
│                                                              │
│  Move any piece to try your own idea.                        │
└──────────────────────────────────────────────────────────────┘

  The student plays Nxe5:

┌──────────────────────────────────────────────────────────────┐
│  Your line:  Nxe5  Bxe5                                      │
│                                                              │
│  Their bishop takes your knight. You gave a knight for a     │
│  pawn.                                                       │
│                                                              │
│  [ Undo ]   [ Keep playing ]   [ Back to the game ]          │
└──────────────────────────────────────────────────────────────┘
```

**B. Another game with this idea (at a stop)**

```
┌──────────────────────────────────────────────────────────────┐
│  Stop 3 of 5 · Move 22                                       │
│  ... (the stop as today) ...                                 │
│                                                              │
│  Remember: before a quiet move, look for a knight move that  │
│  hits two pieces at once.                                    │
│                                                              │
│  ┌────────────────────────────────────────────────────────┐  │
│  │ You had the same kind of chance in another game.       │  │
│  │ [ Show me ]                                            │  │
│  └────────────────────────────────────────────────────────┘  │
└──────────────────────────────────────────────────────────────┘

  "Show me" opens that game's review at that move, with a
  "Back to Watch" link.
```

Words in the card have no numbers and no dates, opponent names or game links in the text.

## 3. In scope (V1)

- A "Pause" control in Watch, available between stops and at any move of the replay.
- While paused, the student's pieces can move; each move gets the engine's reply and one
  sentence built from board facts, the same way the review page's play-any-line does it
  (reuse `services/line_board.py`, no AI words).
- Undo, keep playing, and "Back to the game" (returns to the same move and continues).
- At a stop whose proved idea is fork, skewer, mate in one, free piece or trapped piece,
  look up the student's OWN other games with the matching tag.
- Before offering a game, the board re-checks that the idea is really there at the tagged
  move. If the check fails, the game is not offered.
- For a piece-safety stop, also offer the stronger player's handling from similar
  moments when one exists (reuse, no new matching).
- At most one "another game" offer per stop, and at most two per Watch session.
- "Show me" opens that game on the review page at that move, with a way back.
- Phone and desktop layouts, screenshotted on both.

## 4. Explicitly out of scope (V1)

- Other players' games for fork / skewer / mate / trapped-piece ideas. Public games are
  allowed (Mohit's decision for similar moments), but no store holds those ideas from
  other players yet. V1 uses the student's own games, plus similar moments where the stop
  is a piece-safety stop. Academy children's games are never shown to anyone else.
- Searching master games or puzzles by idea. Lichess puzzle themes do not match our topics
  (91% of the "king safety" puzzles had no king attack), and master games are found by
  opening only.
- Opening the other game inside Watch with its own stops: that needs a Watch build for
  that game (engine + AI writer per game). The review page is used instead.
- Coach memory in the words ("last week you missed this"): the next scope.
- Endgame, combination and plan stops, and letting an AI choose which moments to stop on.
- Pins and endgames as "another game" ideas: Watch stops do not prove a pin idea today,
  and endgame stops do not exist yet.

## 5. Success criteria

Measured over the first four weeks after release, students only (test accounts excluded):

- At least a quarter of Watch sessions that reach a second stop use Pause and play at
  least one move of their own. (Number to be fixed after section 7's baseline.)
- At least a third of "another game" offers are opened.
- No false offers: every offered game passes the board re-check, and a hand check of 30
  offers finds the idea really there in all 30.
- Learning, not just clicks: for students who opened another game for an idea, their
  later stops on that idea are found alone more often than before (answer memory
  states). Reported with how many students it rests on; with few students this is
  read as direction only.

## 6. Open questions

- **Where does "Show me" open?** The review page at that move (proposed), or a small board
  inside the Watch stop. *Unblock:* Mohit's choice after seeing both on a phone.
- **Which side's chance counts?** The tags are from the student's point of view ("you
  missed a fork"). A Watch stop can be the opponent's mistake. Proposal: offer only when the
  stop and the tag are the same direction. *Unblock:* count the matches on the 462 games.
- **Should good moves get offers too?** "You found the critical move here, and in this
  game too." Only "found the critical move" exists as a positive tag. *Unblock:* Mohit.
- **Do the tags hold up?** One tag ("ignored king attack") was already found to over-fire.
  *Unblock:* section 7 measurement.
- **Does Pause cost the free tier anything?** Each tried move is an engine call on the
  server. *Unblock:* read the line_board route's limits; measure one session's calls.

## 7. Pre-code requirements

- Measure on the 462 local games: for each tag used here, the share of tagged moves where
  the board shows the idea at that move. A tag under 90% is left out of V1.
- Count how many Watch stops would get an offer (stop idea × same-direction tag × board
  re-check), so the success numbers are set from data.
- Confirm `routes/line_board.py` accepts every position Watch can pause on (same game,
  same owner checks), or note what it needs.
- Baseline: today's share of Watch sessions that reach a second stop.
- Mohit signs this document.
