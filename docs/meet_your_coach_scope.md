# Meet your coach — "Your First Chess Lesson" — scope

**Status:** DRAFT, awaiting Mohit's sign-off. No product code until signed.
**Written:** 2026-12-09, against `origin/working-code` and `pwc-coaching-pilot` (3ae002f73).
**Brief:** "ChessGuru — Meet Your Coach: Premium Interactive Onboarding" (pasted in chat 2026-12-09).
**Coordinates with:** `docs/north_star_coach_scope.md` (signed 2026-12-09, branch `pwc-coaching-pilot`),
`docs/first_look_scope.md` (draft, unsigned), Landing V3 (`landing-v3-academy`, 47763902a, not merged).

---

## Decided in conversation (signed — Mohit's words in chat)

- **2026-12-09 — never ask the student which area of chess to work on.**
  Mohit, on the existing "What do you want from your chess?" screen: *"we don't
  want to ask users about tactical or endgame or all that sort of stuff"*. The
  coach finds the area from the games. The screen asks only what the student
  wants to change, using the five answers in Scene 2.
  **Built** on `meet-your-coach-onboarding`:
  - The "Tactical awareness / Opening discipline / Endgame precision / Decision
    stability" picker is removed from `Onboarding.jsx`. `focus_intent` had no
    reader, so no coaching behaviour changes.
  - `/welcome` and `/onboarding` ask one question, *"What would you most like to
    change about your chess?"*, with the five answers, from a single list
    (`frontend/src/lib/coachingMotivations.js`). The old four were "serious
    games / steadily better / learn and enjoy / just for fun".
  - Two lines that claimed the answer changes the coaching ("It changes what I
    work on with you", "helps your coach meet you where you are") are cut. No
    code reads `player_motivation` yet (§0), so they were not true. They come
    back once the coach reads the answer (§3).
  - A test guards against the picker returning; it fails against the old file.

---

## 0. Existing surfaces audit

Everything below was read from the code in this session unless marked *not verified*.

| Existing | What it does today | Use in this work |
|---|---|---|
| `/welcome` — `ActivationHub.jsx` | Three steps: why you came (4 choices) → do you play online → puzzles or a coached game. Saves `player_motivation` and `self_assessed_level` through `POST /settings/profile` | **Replaced.** Scenes 1, 2 and 4 take over its job and its URL |
| `/onboarding` — `Onboarding.jsx` | Link Chess.com / Lichess (checked on the server by `/settings/link-account`), import (`/import-games`), save profile, then `POST /journey/first-aha` → `/game/:id`. Falls back to instant DNA, then `/diagnostic` | **Its plumbing is reused unchanged**; its screens are replaced by Scenes 4–5 |
| `POST /settings/profile` (`routes/settings.py`) | Saves motivation / level / rating — and **sets `onboarding_completed = true` on every call** | Reused. Because of that side effect, it is called only when the lesson ends or is skipped, otherwise resume breaks |
| `POST /journey/first-aha` (`routes/journey.py:190`) | Syncs games, picks the most recent **loss**, moves it to the front of the analysis queue | Scene 5's first game. Unchanged |
| `GET /games/{id}/analysis-status` (`routes/games.py:359`) | Real queue state: pending, processing, failed, retrying, analysed | Scene 5 shows these states, word for word. No made-up percentages |
| Lichess OAuth (`routes/oauth.py:73`) and username linking | Existing account connection | Preserved exactly; no new sign-up step |
| Probe bank — `/diagnostic/probe/next`, `/probe/answer`; `backend/data/probe_items.json` | **180** positions from Lichess puzzles, rated **602–2161** (median 1277.5). Three kinds: "can you see …?" (80), "what will they reply?" (60), "your move" (40). Stores the first unaided answer; never shows a position twice | **Scene 3.** These are the brief's three moments: what you notice, what you'd play, what you expect back |
| Diagnostic v2 (`/diagnostic`, 20 puzzles, tiers) | Adaptive placement test | **Not used here.** It is the "examined" feeling the brief rules out |
| `game_story.story_for_game` | Good and bad moments of one game, from move observations | Scene 6's moment and, where one exists, its good decision |
| `objective_practice.recent_strengths` | Board-checked strengths from `move_observations` | Scene 6 strength, when there is one |
| `player_coach_file.read_student` (pilot branch only) | Habit, openings, peer comparison, last game. **A habit needs 3+ games showing it** (`HABIT_MIN_GAMES = 3`) | Scene 7 and the return visit. **Not available minutes after sign-up** |
| AI coaching conversation | Responds to what the student says. **Owner-only**: two switches. 1 of 144 accounts and about 16 s a turn, per the 2026-12-08 memory note, *not re-verified this session* | **Cannot be offered to the public here** (brief: do not expose owner-only coaching). See §6, Q1 |
| `review_tap_reflection` | "Before I explain": tap a reason, find the move, get a reply matched to the cause | Scene 6's interaction for everyone. *Its rollout gating not verified this session* |
| `active-focus` / `current_objective` | The student's current objective. Practice exists for **missed tactics only** | Scene 7's objective and next action |
| `track()` → PostHog + `product_events` | Every event also lands in our own database; **any event name accepted** | All 8 activation events. No backend change |
| Landing V3 design system | Colours, Newsreader + Manrope (self-hosted), `landing-v3.css` | Visual identity. **Not merged to `working-code`** |
| A coach character | **None exists** anywhere in `frontend/src` | Genuinely new |
| `player_motivation` | Saved since July. **Read by no coaching code** — only a stats script | Gap. Scene 2's answer currently reaches nobody (§3) |
| `codex/import-onboarding-primary-v1` | 2 unmerged commits to the same two pages, dated 2026-09-14 | Older than the 11-26 rewrite. Treated as stale, *not confirmed with Mohit* |

**Measured on production, 2026-12-09 (read-only, `analysis_queue` / `users` / `product_events`):**

| | Number |
|---|---|
| Analysis throughput | **6.7 games/hour** over 7 and 30 days; 6.3/hour over the last 24 h |
| Time to analyse one game (wall clock, `completed_at − started_at`) | median **139 s**, p90 659 s (n = 1,124, last 7 days). Of a 19-game sample: Stockfish 78 s, everything after it 22 s. (`duration_seconds` records Stockfish time only — corrected 2026-12-09) |
| Wait in the queue before a game starts | median **0 min**, p90 29 min |
| Sign-ups in the last 90 days | **19**; 11 linked an account; 13 marked onboarding complete; **7 never got an analysed game** |
| Sign-up → first analysed game | median **8 min**, p75 24, p90 83 (n = 12) |
| Sign-up → third analysed game | median **11 min**, p75 40, p90 88 (n = 11) |
| `player_motivation` answered | 11 of 19 (compete 4, improve 3, learn 2, fun 2) |
| Funnel since 2026-09-16, distinct users | `/welcome` action 13 → import done 9 → first-game fast path 8 (activation choices: connect games 10, diagnostic 2, coached game 2) |

What this changes:
- A student who connects an account usually has **three analysed games within about ten minutes**. So Scene 6 can often draw on more than one game in the same sitting. The 7 of 19 who never got one are the real failure: Scene 5's no-games and failure paths matter more than its speed.
- The volumes are tiny: 19 sign-ups in 90 days. No before/after rate comparison will mean anything for months (§5).

**Overlap.** Account connection, import, the first-game fast path, real progress states, the three kinds of chess moment, the moment picker, strengths, the objective, analytics and the memory stores all exist.

**Genuinely new.** The coach character. The scenes and motion. Scene 3's difficulty matched to the student. Verified explanations for the probe positions. Resume. Scene 6 as one connected moment instead of a jump into the full Game Review.

**Decision: REPLACE the two first-run screens (`/welcome`, `/onboarding`); EXTEND everything behind them.**
No new store, detector, assessment engine or analytics system.
Migration is simple: students who already finished onboarding never see this. Anyone mid-way lands on the scene matching what they have done (§3, Resume). `/onboarding` stays as a link into Scene 4.

---

## 1. What it is

A new student meets their coach, not a piece of software. A small ivory chess character says hello and asks what they want to change about their chess. Then it shows them up to three positions picked for their level, one at a time, and asks: what do you notice, what would you play, what do you expect back. It answers each one honestly, never like a test.

Then it asks for their real games. While those are read, it says plainly what it is doing. When the first game is ready, it shows one real moment from it: a good decision if there was one, and the moment that decided the game. It asks what they were thinking. It ends with one thing to work on, says why, and gives one button to start.

The next visit opens where they left off, with the same coach.

The aim is that the student leaves thinking: *"I haven't just registered on another chess website. I've found my personal chess coach."*

## 2. What the student sees

The flow runs full screen with one action per scene. The character sits at the left on desktop and on top on a phone. Phone layouts are in the playable mockup that follows sign-off.

**Scene 1 — Meet your coach**
```
            ╭───╮
           ╭┴┬┬┬┴╮          Hey, I'm your new chess coach.
           │ ◉ ◉ │
           ╰──▾──╯          Before we start improving your chess,
            │███│           I'd love to understand how you play.
           ▕▔▔▔▔▔▏
                            [ Let's get to know each other ]
                            I already know ChessGuru — connect my games →
                            Skip for now
```

**Scene 2 — What would you most like to change?**
```
  (character: listening)   What would you most like to change about your chess?

   ( I'm stuck at the same rating )
   ( I know chess, but keep making mistakes )
   ( I lose games I should be winning )
   ( I want to become a stronger player )
   ( I just want to enjoy learning chess )

  → picks "I lose games I should be winning"
  (character: curious)     "Then the interesting part is what happens after you're
                            ahead. That's exactly what I'll look for in your games."
                            [ Show me how you think ]
```
Each reply is written by us, in advance, for its choice. No AI here.

**Scene 3 — Show me how you think** (up to three; each skippable)
```
  ┌──────────── board ────────────┐   (character: curious)
  │  position chosen near their   │   Black just moved. What do you notice?
  │  level, their side at bottom  │
  └───────────────────────────────┘   ( A piece I can take )  ( A check )
                                      ( Nothing special )    ( Not sure )
  → answer
  (character: appreciating / explaining)
    "You spotted it — the knight on e5 can take on f7 and hit the queen and
     rook together."              ← proved on the board, never written by AI
  [ Next moment ]   [ That's enough for now ]
```
The other two moments: "Your move" (they play it on the board) and "You played Rxf4. What will they reply?" (they play the reply). A wrong answer gets the same warmth as a right one: *"That's a natural move. Here's what the position was hiding…"*

**Scene 4 — Your real games**
```
  (character: encouraging)  Now I'd love to see your actual games.
     [ Connect Lichess ]  [ Connect Chess.com ]
     I don't play online yet →   (goes to Scene 7 with a starting objective)
```

**Scene 5 — Reading your games** (real states only)
```
  ✓ Found 1,284 games on Lichess
  ✓ Your most recent loss, against rook_lover, is first in line
  ◌ Reading it move by move now…        ← queue says "processing"
     Usually under ten minutes. You can leave — I'll keep going.
  While you wait:  [ Try one more position ]
```
On slowness or failure: *"This is taking longer than usual. I'll keep at it. Come back any time and we'll pick up here."* No progress bar is shown, because nothing measures one.

**Scene 6 — First personal discovery**
```
  (character: explaining)
  "Your game against rook_lover. Two moments stood out."

   ✓ Something you did well: move 14, Nd5 — you saw the knight could jump in
     and attack two things at once.
   ● The turning point: move 23. You played Qh5 here.

  ┌──── board before move 23 ─────┐   What were you going for?
  └───────────────────────────────┘   ( Attack ) ( Defend ) ( Get out of danger )
                                      ( Bring a piece in ) ( Not sure )
                                      → "Look again — is there a better move?"
                                        (they try on the board)
```
The coach's reply depends on what they did: whether they found the move, and what reason they tapped. If the game has no proved good decision, that line is left out. Praise is never invented.

**Scene 7 — Begin the coaching relationship**
```
  (character: encouraging)
  "Here's where I'd like us to start:
     Before each move, check what your opponent's last move attacks.
   Why this: in your game against rook_lover the turning point was a threat
   that went unanswered — and you said you lose games you should be winning.
   That's one game, so it's my first guess, not a verdict. I'll check it
   against your next games."

   [ Practise this now ]          (goes to the matching practice, or the review)
   Your plan is on your Home page.
```

**Next visit** (Home):
*"Welcome back. I've now read 9 of your games. The first guess held up in 4 of them — want to see?"*
This line appears only when it is true. Otherwise: *"I've read 9 of your games. Still checking that first guess."*

## 3. In scope (V1)

- The coach character as lightweight SVG with all **10 states**: idle, greeting, listening, thinking, curious, explaining, appreciating, celebrating, encouraging, resting. Blinking, eyes that follow the board, reduced-motion versions. No 3D, no Rive runtime.
- Seven scenes in one route, replacing `/welcome`. `/onboarding` sends people into Scene 4.
- Landing V3 colours and type: Newsreader for a few headlines, Manrope for everything else.
- **Scene 2 answer reaches the coach**: the five answers saved through the existing profile call, and `StudentContext` reads `player_motivation` as *something the student told us*. One field, coordinated with the North Star workstream (its file).
- **Scene 3 from the probe bank**, matched to the student's level (rating from their account or their self-assessed level). Answers go to the existing `probe_attempts`, tagged as coming from onboarding. A position is served only if it has an explanation proved on the board.
- **Scene 4–5 through the existing link, import and first-game calls**, showing only real queue states, and handling: no games, username not found, import failed, analysis slow, analysis failed.
- **Scene 6 from the first analysed game**: one good decision (only if proved), one turning point, the tap-then-find reflection, and the answer saved to the existing reflection store.
- **Scene 7**: one objective with its reason, set through the existing focus mechanism, with one next action: practice where it exists, otherwise that moment in Game Review.
- **Resume**: the scene is worked out from what the student has already done (account linked? first game analysed? reflection answered?), plus a remembered scene number for the first three scenes. Leaving and coming back lands on the right scene. Onboarding is marked complete only at the end of Scene 7 or on skip.
- **Two fast paths**: experienced player → straight to Scene 4 from Scene 1. "Skip for now" → Home, with onboarding marked complete.
- **8 analytics events** through `track()`: `onboarding_started`, `onboarding_account_connected`, `onboarding_intro_completed` / `onboarding_intro_skipped`, `onboarding_discovery_delivered`, `onboarding_discovery_viewed`, `onboarding_coaching_interaction_completed`, `onboarding_objective_opened`, `onboarding_return_visit`.
- Keyboard navigation, screen-reader labels, 44 px tap targets. Screenshots at 390 and 1440 wide before anything is reported done.
- **Evidence pack**: desktop and phone recordings of a new student, an experienced student, a skip, and a resume, plus the character sheet.

## 4. Explicitly out of scope (V1)

- **The AI conversation for public students.** It stays owner-only. The owner's account may see it in Scene 6 behind the existing two switches; everyone else gets the tap-and-find reflection (§6, Q1).
- **Free-text answers for public students**, because nothing could respond to them honestly without the AI (§6, Q1).
- **Pattern claims ("you keep doing X") on day one.** The time is there: the third analysed game arrives in a median 11 minutes. The evidence is not. A first read from one game matches a player's whole history 34.4% of the time; from three games, 46% (`docs/first_look_scope.md`). So when two or three games are ready, Scene 6 may say "I noticed this in two of your first three games" as a labelled first guess, and never as a habit. Habit statements arrive on the return visit, from the coach file.
- **Re-ordering the analysis queue beyond the one first game** that `first-aha` already bumps (§6, Q3).
- Using the character across the rest of the app. It is built so it can be reused, but only onboarding uses it in V1.
- The 20-puzzle diagnostic, the academy set-up flow and the parent flow. All unchanged.
- Sound, confetti and artificial waits.
- A new store, detector, personality reading, questionnaire system or analytics system.
- Deploying. That waits for Mohit's approval.

## 5. Success criteria

Two levels, as the brief asks. **Sample size limits what can be claimed.** There were 19 sign-ups in 90 days, and the current funnel is 13 → 9 → 8 distinct users since 2026-09-16. Any rate comparison would need months, and a "no change" result would mean nothing at that power. So V1 is judged per student: every new sign-up's path is read from `product_events`, and the rates below are tracked, not tested, until volume allows.

- **Technical onboarding:** share of new sign-ups who connect an account or finish Scene 3. Bar: not below today's `/welcome` → `funnel_import_done` rate.
- **Coaching activation (the real one):** share of new sign-ups who **answer the Scene 6 question about their own game**. Bar to be set from the baseline. Today the number is effectively zero: there is no such step.
- **Retention:** share of activated students who return within 7 days and open the objective. Bar to be set from baseline.
- **Honesty guard (must hold at 100%):** every chess sentence shown traces to a proof or a stored engine fact. Checked by the existing per-position verifier on every Scene 3 item and every Scene 6 line before release.

## 6. Open questions

1. **Scene 3 and 6: tap answers only, or typed answers too?**
   *Why open:* the brief wants natural written answers and a coach that responds, but the only thing that can respond to free text is the owner-only AI. *Recommendation:* taps and board moves for everyone; typed answers only where the AI is switched on. *Unblock:* Mohit.
2. **Which character?**
   *Why open:* I proposed an ivory **rook** (sturdy, reliable, "you can lean on me"), with a cobalt band and large expressive eyes. I could not see Take Take Take's coach to check it differs; Duolingo's chess tutor is "Oscar". *Unblock:* Mohit picks from a sheet of 2–3 concepts. A screenshot of the Take Take Take coach would let me check it really differs.
3. **Should a new student's 5–10 most recent games jump the analysis queue, not just one?**
   *Why open:* measured on 2026-12-09, the median wait before a game starts is 0 min, and the third game is ready in a median 11 min. So queue position is rarely the bottleneck. But the p90 wait is 29 min and sign-up → first game is 83 min at p90. *Recommendation:* no change in V1; revisit if Scene 5's slow path fires often. *Unblock:* Mohit.
4. **The coach's name, if any.** *Unblock:* Mohit.
5. **Where does Scene 7's next action go for objectives with no matching practice?** Practice exists for missed tactics only. *Recommendation:* that moment in Game Review. *Unblock:* Mohit.

## 7. Pre-code requirements

- [ ] **Mohit signs this scope** and answers Q1 and Q2.
- [ ] **Landing V3's design system reaches the branch this is built on.** Either `landing-v3-academy` merges, or its `landing-v3.css` tokens and font files are taken alone.
- [ ] **Branch base agreed.** Scene 6 and 7 need `read_student` and `recent_strengths`, which exist only on `pwc-coaching-pilot`. Build on that branch, in a separate worktree so the North Star session's uncommitted files are untouched.
- [x] **Throughput and baseline measured on production (read-only), 2026-12-09.** See the table in §0.
- [ ] **Every Scene 3 probe item gets a board-proved explanation.** Items without one are not served. The list is reviewed before release.
- [ ] `review_tap_reflection`'s gating is read, and confirmed usable for public students.
- [ ] `/audit-pre-code` run before the first file.

## 8. Built so far

**Slice 1 (2026-12-09): Scenes 1 to 5**, at `/welcome` and `/onboarding`. Live since Release 6.

- 68 of the bank's 180 positions have an explanation proved on the board (45 notice, 10 move, 13 reply). Only those are served. `backend/scripts/build_onboarding_moments.py` rebuilds and re-proves the list.
- The first position is the one closest to the student's own rating, else the level they told us, else 1000. Each answer moves the next one by 200. Both numbers are chosen, not measured.
- No coach character yet. `data-slot="coach-mark"` in `components/firstLesson/Stage.jsx` is where it goes.
- Resume lives in the browser. On another device a linked account reopens at Scene 4.
- Known gap: once a game is analysed, a student returning on another device goes to Home and would miss Scene 6.

**Slice 2 (2026-12-09): Scenes 6 and 7, and Scene 2's answer reaches the coach.**

- Scene 2's answer is `StudentContext.wants`: the student's own words, handed over as a wish and not as evidence about their chess.
- Scene 6 (`services/first_discovery.py`) shows one moment only when the board proves it: they were checkmated next move, something was really taken and won, or a move whose gain can be proved was missed. On the latest lost game of 72 students, 42 had one. The rest are told that the coach only shows what it is sure of.
- What they say they were going for goes into `reflection_sessions`, where every coach already reads it. It does not use up Game Review's one conversation about the game.
- Scene 7 shows `coaching_objective.active_objective` when there is one, else a first guess from the moment, and says which of the two it is.
- The existing tap reflection was not reused: it fits 5 of those 72 games.
- Known gap: a student who leaves during Scene 5 for Home never sees Scenes 6 and 7.

**Slice 3 (2026-12-10): the wait, and coming back.** Reading a first game takes minutes.

- Where a student is in the lesson is kept on the account (`users.first_lesson`, saved through `/settings/profile`, returned by `/onboarding/status`). A closed tab or another device carries on at the same scene. The place reached last wins.
- Once a first game has been chosen, its being read no longer counts as having finished. Until they leave the lesson themselves, any page that checks onboarding brings them back to it.
- The waiting page asks every 2 seconds, gives up on a question after 12, and asks at once when a phone is unlocked or the signal returns.
- A session can end mid-lesson (it expired, or the password was changed elsewhere). That goes to the sign-in page and then back.
- "Longer than usual" appears after 10 minutes, not 3: eight real first games took 2 to 98 minutes, half of them over 8.
- `onboarding_return_visit` fires once per sitting. A reload is not a visit.
