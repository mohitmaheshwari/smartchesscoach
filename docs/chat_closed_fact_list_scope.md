# Coach Chat: the closed fact list

Written for Mohit to sign off. Plain words, no code.
Written 2026-12-22, after the 22 December rerun of 110 real answers.

---

## 0. What already exists (the audit, done first)

Before proposing anything, I checked what the chat already has. Two findings
change the shape of this work.

**The engine read per question is already built.** `_move_facts_blocking` in
`backend/services/coach_chat.py:683` starts Stockfish, searches at depth 12
(`COACH_CHAT_DEPTH`), gives up after 8 seconds (`COACH_CHAT_ENGINE_TIMEOUT_S`)
and remembers the last 128 positions. It already runs for a live game, for a
move the student tries on the board, and for any reviewed move whose stored row
cannot be used. So "let the engine look at each question" is not a new thing to
build. It is running today.

**It is switched off on purpose for the one path that matters most.** When the
student asks about a move in his own reviewed game, the chat uses the card's own
stored search instead (`facts_from_stored`, `coach_chat.py:717`). That was a
deliberate choice and it is the right one: the card and the chat must never name
two different best moves. They did once, and that is why the rule exists.

**What the stored row is missing.** It carries one line after the move he
played, and one after the better move. Nothing else. No answer to "what happens
if they take back", no piece count at each step, nothing after the other moves
the engine looked at. That gap is why 64 of the 110 answers had to reach past
the card to say anything at all.

**What already proves things on the board.** There are four provers in the chat
now: the fork and attack prover, the recapture prover, the mate prover and the
settled-count reader. Each was added after a false sentence reached a student.
They work. The problem is that each one answers a question only after the model
has already asked it the wrong way.

**Decision: EXTEND, not a new surface.** We extend the fact builder the chat
already uses, and we add one step after the model answers. We do not build a
second chat, a second engine path or a second store.

---

## 1. What it is

Today the coach is told some checked chess, writes an answer in its own words,
and then a row of checks tries to catch anything it made up. After four rounds
of fixes it still makes things up: in the last run it told a student the
opponent's king could take a piece back when that move was not legal.

The closed fact list turns this the other way round. Before the coach is asked
anything, the code works out every fact about this one move and writes them
down as a list: the moves, who can take back on each square, the piece count at
each step, the forks and attacks. The coach may then write English about the
things on that list and nothing else. Any move, square or amount in its answer
that is not on the list is cut out before any checking happens.

This is the standing rule — the coach writes English, never chess — built as
code instead of asked for in a prompt.

---

## 2. What the student sees

Almost the same coach, with two differences he will notice.

Today, on the position where he played Nxf7:

> Nxf7 works because you take the pawn, and your opponent's king can take your
> knight back, so it's an even trade.

That king move is not legal. With the list:

> Nxf7 takes the pawn on f7. Nothing of theirs can take back there, so you keep
> it. It was as good as anything else on the board.

And where the list is thin, he gets less rather than something invented:

> I don't know yet why that move works. What I can tell you is that it takes the
> pawn on f7.

He will see "I don't know that yet" a little more often at first, and he will
stop seeing moves that cannot be played.

---

## 3. What goes on the list

Everything here comes from the board or the engine. Nothing is written by a
model.

- Every move named: the move he played, the engine's better move, and the moves
  in each of their lines.
- For each of those moves: what it takes, if anything, and what that piece is.
- For each square a piece lands on: every legal capture on that square, and
  whose piece makes it. This is the recapture list.
- The piece count from his side at each step of each line, in pawns.
- Every fork and attack the moved piece makes, square by square.
- Whether any position in the lines is check, checkmate or stalemate.
- The grade the card shows, and the better move the card names.

## What gets cut

After the coach answers, and before anything else:

- Any move named that is not on the list.
- Any square named that no listed move touches.
- Any amount ("a pawn down", "an even trade") that no listed count supports.
- Any claim that one move stops, allows or threatens another, unless a prover
  on the list settled it.

A sentence that loses a cut piece is dropped whole, not patched. If every
sentence is dropped, the student is told the coach does not know yet. The
existing checks stay where they are, behind the cut, as a second net.

---

## 4. In scope (V1)

- The list is built for one move: the one the student is asking about.
- It is built from the stored card search first, then topped up by the engine
  for what the stored row does not carry (the recaptures, the counts, the lines
  after the other moves).
- The card still owns the grade and the better move. The engine top-up may not
  change either. This is the rule that keeps the card and the chat agreeing.
- The cut runs on every answer, on all three surfaces: Home, Game Review and
  Play with Coach.
- Every cut is written to the log with the sentence and the reason, so we can
  count them.

## 5. Explicitly out of scope (V1)

- No change to the shared caption checker (`narrator_claim_verifier.py`). The
  chat's packet is thin, not that check, and that file is shared with the
  caption pipeline and has its own owner.
- No list for a whole game or a whole opening. One move at a time.
- No new store and no new collection. Memory rule: never add an eighth store.
- No change to how the coach's personality or wording is chosen.
- No change to the card itself. Cards that disagree with themselves stay a
  Game Review matter; 27 did in the last run.
- Deeper search than today's depth 12 is not part of V1.

---

## 6. The engine budget per question

**Measured on 22 December, on the production box, on the same 110 positions.**
An earlier draft of this page quoted a 9 December note putting the engine start
at 0.683 seconds. I re-measured it today and that number is out of date — the
server moved on 9 December, so the old reading was taken on a different box.
Five fresh starts: 0.432, 0.196, 0.226, 0.235, 0.192 seconds. Median 0.226,
worst 0.432. The coordinator's "a few hundred ms" was right and my correction
of it was wrong.

The budget, measured today on all 110 positions, four moves considered, six
plies of line each — at both depths, because the depth turns out to be a real
choice and not a detail:

| | depth 12 (what the chat uses now) | depth 18 (what the card is graded at) |
|---|---|---|
| engine start | 0.23s median, 0.43s worst | 0.22s median, 0.40s worst |
| search, one position | **0.13s** median, 0.64s worst | **1.95s** median, **6.12s** worst |
| all 110 positions | 18.9s | 223s |
| against the 8s engine cap | never close | worst case 6.12s, close |
| whole answer cap | 15s, unchanged | 15s, unchanged |

At depth 12 a question costs about a third of a second of server time, start
included — nowhere near either cap. At depth 18 the worst position took 6.12
seconds against an 8-second cap, and that was one search on an otherwise idle
core. Under real load, several students at once, depth 18 would start timing
out, and a timeout means the coach falls back to saying less.

No model money either way: the list is built by the engine and the board, and
the model is called exactly once, as it is now.

**The choice this forces.** Depth 12 is free but names a different best move
more often than depth 18 does (see the open question below). Depth 18 matches
the card better and nearly fills the budget. My recommendation is depth 12 for
the list, with the best move never taken from it — the card keeps that job, as
it does today. Then the depth only has to be good enough for recaptures,
counts and forks, which are facts the board settles and not matters of
judgement, and which barely move with depth at all.

If it ever does get slow, the fix is a pool of engines, one per request in
flight. It must be a pool and not one shared engine: one shared engine graded
hung queens as good moves once, and the fix was exactly that pool.

Hard rule: if the engine does not answer in time, the list is whatever the
stored card gives, and the coach says less. The student never waits longer than
he does today.

---

## 7. Success criteria

Measured the same way as the last three runs: 110 real questions on real games,
every answer read by hand and board-checked.

1. **Zero false chess claims in 110.** Not "fewer". The last four runs scored
   at least 4, at least 4, 4 and 3. This is the bar that has never been met.
2. **At least 7 answers in 10 add a named move or a real line** beyond what the
   card already says. It is 5.4 now. A thin verdict does not count.
3. **No held sentence reaches a student.** It was 5 in 28 before today's fix;
   today's fix should hold it at 0, and this must stay 0.
4. **Nothing waits longer.** The time per answer must not rise above today's.

Honest warning on criterion 2: cutting everything off the list will trim the
loose joining sentences too. My estimate is that it drops to 4 or 5 of 10 first
and climbs back as the list grows. If it is still under 7 after the list is in,
the answer is a longer list, not a looser cut.

---

## 8. Open questions

- ~~**Does the engine top-up ever disagree with the card's better move?**~~
  **SETTLED, 22 December**, and the answer decides the design. I ran a fresh
  search on all 110 positions at the card's own depth and then looked up the
  card's best move inside the same search, so a "disagreement" could be told
  apart from a tie:

  | | of 110 |
  |---|---|
  | engine's top move **is** the card's best move | 85 |
  | a different move, but a tie (within 20cp) — either is best | 16 |
  | a different move, close (21–50cp) | 1 |
  | genuinely different (51cp or more, or not in the top 8) | **7** |

  The median gap across every compared pair is **9 centipawns**. So in 101 of
  110 the two either agree or are picking between equally good moves.

  All seven real disagreements are **late endgames** — 8 to 14 pieces left. In
  those, a deeper search sees a forced result the card's search did not. One of
  the seven shows a gap of 98,870 centipawns, which is not a 988-pawn gap: it
  is the mate sentinel, in a 9-piece position where the engine has found a
  forced mate.

  **What this settles.** The top-up is safe to build, on one condition that
  was already in the plan: the card keeps the best move and the grade, and the
  top-up supplies only board facts — who can take back, the counts, the forks,
  the mates. Those facts barely move with depth, so depth 12 is enough for them
  and the budget stays at a third of a second. The chat then never has a second
  opinion about the best move, because it is never asked for one.
- ~~**How thin is the list on a quiet position?**~~ **SETTLED, 22 December.**
  I built the list for all 110 positions and counted. The worry was
  unfounded: the median position carries **66 facts**, the thinnest carries
  18, and **not one** of the 110 has fewer than three. Even a quiet move has a
  long recapture list and a count at every ply. So the coach will not be left
  with nothing to say because the list is empty — if it still says little, that
  will be for some other reason.
- **Does the cut need the student's own history on the list too?** The coach
  also says things about his play across games. That is not chess on a board
  and this list does not cover it. Settled by: your call on whether that is a
  second list or stays as it is.

---

## 9. Before any code is written

1. ~~You sign this document explicitly.~~ **DONE — Mohit, 22 December, "go
   ahead", in answer to the sentence saying nothing would be built until he
   signed.**
2. ~~The engine top-up is measured on the 110 positions: how long, how often it
   disagrees with the card, how thin the list comes out.~~ **DONE, 22
   December.** All three numbers are in section 6 and section 8. Nothing in
   them blocks the build; one of them (the depth) changed the recommendation.
3. The coordinator says which release it goes in. **Open.**
4. A rerun of the 110 is approved by Mohit separately, as every previous one
   was. **Open — and it is the last gate, not the first.**

Gates 1 and 2 are done. Gate 3 is the coordinator's. The build may start; the
rerun that judges it may not, until gate 4.
