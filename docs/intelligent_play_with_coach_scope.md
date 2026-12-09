# Intelligent Play With Coach — scope

**Status:** awaiting product-owner signoff
**Date:** 2026-12-08
**Branch:** `coaching-cycle`
**Follows:** the accepted practice loop (`765e008be`) and
`docs/objective_practice_connection_scope.md`

---

## 0. Existing surfaces audit

Done before anything else, because the standing instruction is *if the
capability already exists, connect it*. Everything below was read in the
repository on 2026-12-08 and the file and line are given.

### What already exists and is already wired

| Capability | Where | State |
|---|---|---|
| **Deciding whether to speak at all** | `coach_play/coaching_triggers.py`, called at `routes/coach_play.py:9693` | **Live.** Rating-aware thresholds for 7 rating bands. Its stated philosophy is already "don't interrupt on every move". |
| **What kind of thing to say** | `CoachTriggerType` in the same file | **Live.** Five types: `ENCOURAGEMENT`, `REFLECTION` (ask why), `TEACHING` (explain), `WARNING`, `NONE` (stay silent). These are almost exactly the five choices the objective asks for. |
| **A record of each decision** | `coaching_decisions[]` on the session doc | **Live.** Carries `layer`, `source`, `delivered_at`, `outcome`, `interruption_duration_ms`. |
| **Observing each move** | `coach_play/live_behavior_extractor.py`, called at `coach_play/coach_game_session.py:658` | **Live.** |
| **AI coaching conversation** | `services/coaching_conversation.py` | **Built**, owner-only pilot. Now already fed the student's objective, strengths and practice outcomes. |
| **Historical understanding** | `objective_practice.practice_history` / `coaching_carry` / `recent_strengths`, `session_goal_service`, `focus_bridge` | **Live** on the practice loop. |
| **An in-game response channel** | `POST /coach/play/geometry-moment/respond` | **Live**, but only for one narrow kind of moment. |

### The three real gaps

1. **The live coach does not know what the session is about.** The trigger
   decides purely on how much the move cost. It cannot prefer to speak about
   the one thing this student is working on, or stay quiet about the rest.
2. **Nothing turns a game into retained understanding.** `coaching_decisions`
   is read by the admin page and for redisplay. No later session or lesson
   reads it. This is why `coach_sessions` carries empty observation fields.
3. **There is no general ask-and-listen step.** The coach can say things. It
   cannot ask this student *why* they played a move and use the answer, except
   in the one geometry case.

### Decision: **EXTEND**, on all three counts

No new trigger system, no new observation system, no new memory store. The
work is three connections between parts that already exist.

---

## 1. What it is

While you play a game against the coach, it already watches every move and
already decides whether to say something. What it cannot do is connect that to
anything it knows about you, or remember any of it afterwards.

This change makes one game a coaching session. Before the game the coach picks
the one thing it wants to watch for, based on what it already knows about you.
During the game it mostly stays quiet, and speaks when that particular thing
comes up. When it is worth it, it asks you what you were thinking, listens to
the answer, and keeps playing. Afterwards it keeps the handful of things it
learned, and the next session opens from them.

**One objective to start with: `missed_tactic`.** Chosen because it is the
demonstration student's own active focus, the practice loop already holds his
history on it, and it is one of only two objectives with board evidence behind
it. Not chosen by coverage.

---

## 2. What the student sees

**Before the first move**

```
┌──────────────────────────────────────────────┐
│ ◎  Before we start                           │
│                                              │
│ Last time you found these once I pointed at  │
│ the square. Today I want to see you spot one │
│ on your own, so I will mostly stay out of    │
│ your way.                                    │
│                                              │
│ I'll say something when it matters.          │
└──────────────────────────────────────────────┘
```

**Most moves: nothing at all.** No card, no interruption.

**When the thing the session is about actually happens**

```
┌──────────────────────────────────────────────┐
│ ◎  Hold on a second                          │
│                                              │
│ There was something to win there. Before I   │
│ show you — what were you looking at when you │
│ played Rfd8?                                 │
│                                              │
│ [ I didn't see anything ]                    │
│ [ I saw it but it looked bad for me ]        │
│ [ I was worried about their threat ]         │
│ [ Tell me ]                                  │
└──────────────────────────────────────────────┘
```

Taps, not typing. The four answers are the four different reasons this
actually happens, and they lead to different coaching:

- *didn't see it* → the coach shows the move and what it won. Next session it
  watches for whether he is scanning for captures at all.
- *saw it, looked bad* → this is a calculation problem, not a blindness
  problem. The coach walks the line out instead of pointing at the square.
- *worried about their threat* → the coach checks whether the threat was real,
  and says so either way.
- *tell me* → straight explanation, no interrogation.

**When he gets it right**

```
┌──────────────────────────────────────────────┐
│ ✦  That's the one.                           │
│    Nxe4 wins a piece and you took it         │
│    without being asked.                      │
└──────────────────────────────────────────────┘
```

Then the game continues. The coach never blocks the board.

**Next session**, the opening card reflects what happened:

> Last game you told me you saw the fork but thought it looked bad for you.
> Let's do one of those together before we play.

---

## 3. In scope (V1)

- One objective: `missed_tactic`.
- The session picks its objective at start from what the coach already knows
  (active focus + practice history), and says so in one sentence.
- The existing trigger gains one input: the session's objective. When the
  objective's own situation occurs, it may speak even if the cost was modest;
  when something unrelated happens, the existing thresholds are unchanged.
- A cap on interruptions per game, so the coach cannot become noise.
- One ask-and-listen moment per game at most, tap-only, four fixed answers,
  no typing.
- The answer is stored and it changes the next session's opening and the next
  lesson chosen.
- Appreciation when he finds the thing unprompted, using the existing
  board-checked strength sentences.
- Everything the coach says about the board goes through the existing caption
  verifier. No new prose path.

## 4. Explicitly out of scope (V1)

- Any second objective (`piece_safety` and the rest stay on the practice loop).
- Any new detector, classifier, score or behavioural model.
- Free-text student input.
- An AI call per move. The AI is called at most once per game, at the ask
  moment, and only to turn established board facts into English.
- Changing the opponent's strength or the Maia human-policy opponent.
- Any backfill of past sessions.
- Broad rollout. Restricted to the product owner's account until accepted.

## 5. Success criteria

Behaviour-changing, demonstrated in the running product, not in tests:

1. One real Play With Coach session where the coach stays silent for most
   moves and speaks on the objective's own moment.
2. The student's tapped answer visibly changes what the coach says next.
3. A second session that opens differently *because of* the first, with the
   specific thing carried across named in the opening line.
4. Zero unverified chess claims: every board sentence passes the existing
   verifier, checked by hand on the actual board as well.

## 6. Open questions

- **Question:** How many interruptions per game is too many?
  **Why unresolved:** no data on this; the practice loop has no equivalent.
  **Unblocking step:** start at one ask plus at most two short remarks, play a
  real game, and let the owner say whether it felt like coaching or nagging.

- **Question:** Should the coach speak at the moment the chance is missed, or
  wait until the opponent has replied?
  **Why unresolved:** speaking immediately is clearer but reveals that
  something happened; waiting is more realistic but harder to follow.
  **Unblocking step:** owner's judgement on the first played session.

- **Question:** Does the tapped answer belong in the player coach file, or
  only on the session?
  **Why unresolved:** there are already seven answer stores and the standing
  instruction is never to add an eighth.
  **Unblocking step:** pick the one of the seven that the next session already
  reads, and use it. Resolved during build, not by a new store.

## 7. Pre-code requirements

- [x] Section 0 audit complete, EXTEND path identified.
- [x] The practice loop accepted by the owner (`765e008be`).
- [x] Sandbox available for a live demonstration without touching production.
- [ ] **Owner signoff on this document.**
- [ ] Owner's answer on the first open question, or explicit "start with your
      suggestion and show me".
