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

One correction for the record. The coordinator's note to you said an engine
read costs "a few hundred ms". Our own notes say otherwise. A measurement
recorded on 9 December puts the **engine start alone at 0.683 seconds** —
longer than a whole analysis took that day (0.503s). I have not re-run that
measurement today, so treat the number as our last reading and not as fresh
proof. What I did check today, in the code: the chat starts a fresh engine on
every call (`coach_chat.py:694`), so whatever the start costs, it is paid every
time unless we change that.

So the honest budget:

| | now | with the list |
|---|---|---|
| engine search | depth 12, under 8s cap | same depth |
| engine starts per question | 1, when it runs at all | 1 |
| spent before the coach is asked | up to 8s | up to 8s |
| whole answer cap | 15s | 15s, unchanged |

The cost is server time, not model money — you have said compute is not a
constraint. The thing to watch is the **engine start**, not the search. If the
answer gets slow, the fix is to reuse engines from a pool, one per request in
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

- **Does the engine top-up ever disagree with the card's better move?** Not
  known. It must not be allowed to, but I have not measured how often it would
  want to. Settled by: running the top-up on the same 110 positions and
  counting.
- **How thin is the list on a quiet position?** A move that takes nothing and
  forks nothing may leave almost nothing to say. Settled by: building the list
  for the 110 and counting how many have fewer than three facts.
- **Does the cut need the student's own history on the list too?** The coach
  also says things about his play across games. That is not chess on a board
  and this list does not cover it. Settled by: your call on whether that is a
  second list or stays as it is.

---

## 9. Before any code is written

1. You sign this document explicitly. "Sounds good" is not a sign-off.
2. The engine top-up is measured on the 110 positions: how long, how often it
   disagrees with the card, how thin the list comes out.
3. The coordinator says which release it goes in.
4. A rerun of the 110 is approved by you separately, as every previous one was.

Nothing is built until item 1 is done.
