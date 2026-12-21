# Intelligent Watch with Coach — scope

Status: open questions ANSWERED by Mohit 2026-12-21 (section 6). Code waits for the
coordinator's lane assignment; pre-code measurement (section 7) may start.

Source: the "ChessGuru — Intelligent Watch with Coach" brief Mohit sent twice on
2026-12-21 (sections 1–14 of that brief are the requirements; this document does not
repeat them). This scope fixes the ORDER and the FIRST TWO PHASES, in the brief's own
priority order. `docs/watch_explore_and_other_games_scope.md` becomes part of phase 2.

## 0. Existing surfaces audit

Checked in the code that release-163 carries, 2026-12-21. "Not checked" is marked.

| Brief section | Exists today | Gap |
|---|---|---|
| §2 Student context | Watch receives `player_coach_file.student_read` and coach memory by idea (`answer_memory.watch_memory`). The review coach (`coaching_conversation_runtime.build_student_context`) also gets objective, strengths, practice results, past answers. | Watch uses less context than the review coach. |
| §3 Moment selection | `watch_session/picker.py`: costly moves both sides, "looks free", "their gift", good finds (Maia-proved), one opening/known-trap stop, at most 2 stops per topic, memory reorders (`teach_once`). | Only mistake-shaped and good-find moments. No threat, plan, endgame or "taught before" moments. |
| §4 Openings | Known traps and departures (`watch_session/opening.py`), master model games (scope §16), T1 opening coach, opening explorer. | No structure / pawn-break stops in Watch. |
| §5 Middlegame | `structure_plan_database.py`, `pawn_structure_service.py` exist; used by `routes/coach.py` and `intelligent_position_coach.py`, not by Watch. | Not checked: whether that plan content is correct on real games. |
| §6 Endgames | `endgame_classifier.py`, `endgame_goal_check.py`, 10 lessons (`data/endgames.json`), endgame mode in Play with Coach. Tablebases: compose default `SYZYGY_MAX_MEN=0` (off). Not checked on the live server. | No endgame stops in Watch. |
| §7 Questions | Review coach acts: ask (board / text / options), explain, demonstrate, appreciate, silent (`coaching_conversation.py`). Watch's first beat is a question. | Watch asks mostly "what would you play?". |
| §8 Exploration | Review "play any line" (`routes/line_board.py`); Watch `/try` at stops with hint and second try (`try_move.py`, best/good/playable/mistake). | Watch board locked between stops. |
| §9 Comparison | `similar_moments.py`: a stronger player's public game, piece safety only. Game tags with move numbers (`game_tags.py`). | No "works here, fails there". |
| §10 Whole game | `game_story.py`, story tags. | Not checked how far it links causes. |
| §12 Memory | `answer_memory.STATES`: no evidence, solid alone, with help, struggling, slipped, used in games, each mapped to a teaching decision (`DECISIONS`). | Watch's words do not use it. |

**Decision: EXTEND Watch.** One Watch, one picker, one memory. No new store, no new
detector family (brief §14).

## 1. What it is

Watch stops choosing moments only by how much a move cost. It builds a wider list of
board-proved moments — mistakes, good decisions, threats the student had to see, ideas
they were taught before, endgame transitions — and picks the few that fit THIS student,
using what coach memory says they know. At each stop it asks the question that fits the
moment (not always "what would you play?"), and between stops the student can pause
anywhere and try their own idea.

## 2. What the user sees

Same game, two students (move 18, the opponent just played Bg4 pinning the knight):

```
Student A (memory: pins = struggling)        Student B (memory: pins = solid alone)
┌───────────────────────────────────┐        ┌───────────────────────────────────┐
│ Stop 2 of 4 · after 18.Bg4        │        │ (no stop here — the coach lets     │
│                                   │        │  these moves play on)              │
│ What is your opponent threatening │        │                                   │
│ now?                              │        │ Stop 2 of 3 · move 24             │
│ [move a piece to show it]         │        │ You found Rd1 here, the move most  │
│ ...                               │        │ players miss. What did you see?    │
│ Remember: when a bishop lines up  │        └───────────────────────────────────┘
│ on your knight and queen, check   │
│ what moving the knight would cost.│
└───────────────────────────────────┘

Any move, either student:   [ ⏸ Pause ]  → move any piece, the coach answers,
                            [ Back to the game ]
```

## 3. In scope — phase 1 and phase 2 (brief §14 items 1 and 2)

**Phase 1: personalized stop selection**
- New candidate kinds, each proved on the board before it can be picked:
  opponent threat (the stored `threat` the student had to answer), a previously taught
  idea appearing again (memory idea × `stop_ideas`), endgame transition (classifier).
- Code ranks candidates from memory state (struggling / slipped first, solid alone last
  or skipped), the current objective, and variety (no topic more than twice, quiet
  stretches allowed).
- The AI receives only the ranked, verified shortlist plus the student context, and may
  reorder or drop stops and choose each stop's question type. It cannot add a moment.
  Its reason is stored with the session.
- Question types in V1: what would you play / what are they threatening / what did you
  see (good find). Answers go to existing answer memory.

**Phase 2: free exploration and contextual questions**
- Everything in `docs/watch_explore_and_other_games_scope.md` (pause anywhere, another
  game with the same idea, similar moments for piece safety).

## 4. Explicitly out of scope (now)

- Brief §14 items 3–6: whole-combination play, opening and positional (plan) stops,
  endgame practice against the coach, follow-up in later rated games. Each gets its own
  short scope after phase 2.
- AI adding moments the code did not prove. (Later phase, decided above: the AI may
  propose a position, and it becomes a stop only after the board and engine check it.)
- Plan or pawn-structure words until `structure_plan_database` is checked on real games.
- Rating-tier experiences: memory state per idea decides depth (rating only when there is
  no evidence).

## 5. Success criteria

- On the 466 local games, before any student sees it: zero stops whose claim the board
  check rejects; each student's session differs from another student's on the same kind
  of game where their memory differs (shown side by side, as in section 2).
- After release, four weeks, real students only: share of stops answered (not skipped)
  rises against today's baseline; share of sessions finished rises; for ideas taught in
  Watch, later stops on the same idea move up a memory state (with how many students it
  rests on).

## 6. Decisions and open questions

**Mohit's decisions, 2026-12-21:**
- "AI may rank, select and drop verified stops, but cannot directly add an unverified
  stop." Later: "AI should be allowed to propose interesting positions—including quiet
  strategic moments—and request chess verification before they become eligible stops.
  Otherwise, our existing detectors will still limit what the coach can teach." (A later
  phase: the AI proposes a position, code checks it, only then can it be a stop.)
- Paid measurements: yes. "Measure ranking quality, cost and response time with a small,
  capped test." Live answer rates are measured "during the actual student pilot,
  distinguishing real students from test accounts."
- "AI should have freedom to decide what is worth teaching, but never authority to decide
  what is true on the chessboard."

**The questions as first asked (kept for the record):**

- **AI selection (brief §3, §11).** Today's 2...Nc6 card shows an AI given a bad moment
  praises it. Proposal above: code proves and ranks, AI reorders / drops / picks the
  question. Mohit to confirm.
- **Answer rate (brief §7).** Thinking diagnosis needs answers; earlier notes say the
  median student gave one. Not re-measured. *Unblock:* measure on live with Mohit's OK.
- **Cost.** One extra AI call per Watch session for the ranking. *Unblock:* measure tokens
  on local games (paid run, Mohit's OK).
- **Plan content (brief §5).** *Unblock:* board-check `structure_plan_database` on the 466
  games before phase 4.

## 7. Pre-code requirements

- Run the current Watch picker on local games (needs the Maia / engine setup the PC worker
  uses) to get today's stop mix as the baseline.
- Count, on the same games, how many new-kind candidates (threat, taught-before, endgame
  transition) pass the board check.
- Mohit signs this document; the coordinator assigns the lane (Watch files are not
  playwithcoach's review-conversation files).
