# Play on Lichess, through ChessGuru — Scope

Status: **SIGNED, including the board** (Mohit, 2026-11-25: *"go ahead and give me a
feature, maybe a separate section inside play with coach, play vs human, something
and then shows lichess board"*). An earlier signoff the same day covered pre-code
work only — the chokepoint audit and the guard test — and both are done and
recorded below; the audit changed the design.

**Placement changed by that signoff.** This document originally proposed a new
route, `/play/online`. Mohit asked for it as a **section inside Play with Coach**
("play vs human"), which is better and is what we are building: Play with Coach
already owns setup, board and sidebar, so this becomes a third mode beside the
coach game and the lesson modes rather than a fourth board implementation.
`/play/online` below should be read as "the Play-vs-Human section of
`/play-with-coach`"; the flow, the sealed panel and the guard are unchanged.

**Guard built first, as promised.** `backend/services/live_play_guard.py` plus
`LivePlayGuardMiddleware`, registered inside CORS in `server.py`. 20 tests pass
across the structural gate and a new behavioural suite, and the behavioural suite
is mutation-checked — see §3.
Written: 2026-11-25. Audit base: `working-code` @ 502a6856 (live), plus prod reads
and Lichess source reads the same day.

Mohit, 2026-11-25: "chessriro is doing it, why can't we, we should too." Verified:
they are, and we can. This document says what we would build and what it costs.

---

## 0. Existing surfaces audit

| Area | What exists today | Evidence |
|---|---|---|
| Playing on the site | Only against our engine (Play with Coach). A finished coach game is written to `games` with `platform: "coach"`. | `backend/routes/coach_play.py:8539` |
| Playing a real person | Nothing. No seek, challenge, lobby or matchmaking code. | grep over `backend/`, `frontend/src` |
| Lichess play API | Nothing. The only mention of `board:play` in the repo is a comment explaining why we had not built it. | `backend/services/lichess_live_watch.py:34` |
| Lichess OAuth | PKCE flow built and working, but requests `preference:read email:read` only. | `backend/routes/oauth.py:46` |
| A board we could reuse | `react-chessboard@4.6.0` + `chess.js@1.4.0`, already driving `CoachPlayBoard.jsx`. | `frontend/package.json:44,58` |
| Streaming / long-lived connections | **None.** No websocket endpoint, no line-stream consumer anywhere in the backend. | grep for `websocket`, `aiter_lines`, `httpx` streaming over `backend/` |
| Backend process model | One uvicorn process, no `--workers`. In-memory per-user state is possible at this scale, and every deploy destroys it. | `docker/supervisord.conf:15`, `Dockerfile.backend:56` |
| Knowing a Lichess game ended | Shipped today: a 10-second watcher on `users/status` fires the existing sync. Verified live on 5 real game endings. | `services/lichess_live_watch.py`, live at 502a6856 |
| Review of a finished game | Complete. `/game/:gameId` → LabV2 → GameDecryptionV5. | existing route |
| Connected Lichess accounts | **23**, measured live inside the prod container on 2026-11-25. | `lichess_usernames(db)` probe |

### What Lichess actually permits

All verbatim, from Lichess's own sources, read 2026-11-25:

- Board tag, [lichess-api.yaml](https://raw.githubusercontent.com/lichess-org/api/master/doc/specs/lichess-api.yaml):
  *"Play on Lichess with physical boards and third-party clients. Works with normal
  Lichess accounts. Engine play or assistance is forbidden."*
- Board restrictions, same file: *"Engine assistance, or any kind of outside help, is
  forbidden"* and *"Time controls: Rapid, Classical and Correspondence only. For direct
  challenges, games vs AI, and bulk pairing, Blitz is also possible."*

So a third-party client is a **supported** use, not a tolerated one. The enforcement is
a runtime setting, `boardApiBadRefererRegex`, described in code as *"Board API: referer
domains that use engine, as a regex"*, default `"-"` (matches nothing); its production
value is not public
([BoardReport.scala](https://raw.githubusercontent.com/lichess-org/lila/master/modules/bot/src/main/BoardReport.scala)).
A match publishes `BoardApiMark`, which `modules/mod/.../Env.scala` subscribes to with
`api.autoEngine(...)` → `userRepo.setEngine` — a **full engine mark on our user**, plus a
mod note reading `"Board API: <our domain>"`, auto-processed cheat reports and rating
refunds to their opponents
([Env.scala](https://raw.githubusercontent.com/lichess-org/lila/master/modules/mod/src/main/Env.scala),
[ModApi.scala](https://raw.githubusercontent.com/lichess-org/lila/master/modules/mod/src/main/ModApi.scala)).
It is checked once per game at ply `5 + (createdAt.toSeconds % 20)`, then fires after a
randomised delay that is **longest for the weakest players** (base 24 minutes under 1800,
0 above 2500). It is built to be invisible to A/B testing.

**Read that twice: the penalty does not land on us. It lands on the player.** An account
they have had for years, marked as a cheat, because of a panel we drew.

### What Chessiro actually ships

From their own blog, [introducing-play](https://chessiro.com/blog/introducing-play):
*"Play is powered by Lichess. Sign in to Chessiro, connect your Lichess account, choose
Play Online, and Chessiro will use Lichess to find your opponent while you play on
Chessiro's board."* Time controls *"start at 10+0"* and go up to 60+0 — exactly the
Rapid-and-slower restriction. Their framing is *"Play First, Review After."* They show
**no coaching during the game.** Their separate bot mode is their own Maia, not Lichess.

### Overlap and differentiation

**Overlap.** The board, the game record, the analysis queue, the review page, the Lichess
OAuth flow and the priority logic that puts a just-finished game at the front of the queue
all exist and are reused unchanged.

**Genuine differentiation — and it is not the playing.** Lichess already runs the game
better than we will. What we add is that the game *ends inside the coaching product*. The
player does not have to remember to come back; they are already here, and the review opens
on the last move. That is the one thing our funnel has never had.

**What this obsoletes.** [docs/play_on_site_scope.md](play_on_site_scope.md) (draft
2026-11-02, never signed) proposed player-vs-player on our own server. Its own stated
risk was *"plain play here would be a worse Lichess"*, and its unanswerable problem was an
empty lobby — 8 people other than Mohit opened a page in 30 days. Playing through Lichess
is the version of that idea that has opponents. **If this document is signed, the 11-02
draft should be closed as superseded, not built.**

**Decision: EXTEND.** One new live surface, every existing surface after the last move
reused as-is.

---

## 1. What it is

You start a game on ChessGuru. We find you a real opponent on Lichess — a real person, a
real rated game on your real Lichess account — and you play it on our board. While the
game is running we tell you nothing about the position, because Lichess forbids it and
because a player who gets help is not playing. The moment the game ends, your review is
already open on the move where it turned. You never leave the site, and you never have to
remember to come back.

---

## 2. What the user sees

**Starting a game** (`/play/online`)

```
┌──────────────────────────────────────────────┐
│  Play a real opponent                        │
│                                              │
│  [ 10 | 0 ]    [ 10 | 5 ]    [ 15 | 10 ]     │
│                                              │
│  Rated on Lichess. Your Lichess rating       │
│  counts, win or lose.                        │
│                                              │
│  Playing as bhutramohit  ·  1834 rapid       │
└──────────────────────────────────────────────┘
```

**While the game is live** — bare board, plus a visibly sealed review panel:

```
┌──────────────────────────────────────────────┐
│  Arjun_90          1823            9:41      │
│                                              │
│            [    the board    ]               │
│                                              │
│  You               1780           10:02      │
│  [ Offer draw ]  [ Resign ]      ● connected │
├──────────────────────────────────────────────┤
│  🔒  Your review opens when this game ends.  │
│                                              │
│  No help while you play — that is the rule   │
│  on Lichess, and it is the only way the       │
│  game tells us anything true about you.       │
└──────────────────────────────────────────────┘
```

Nothing engine-derived is sent to the browser while the game is playable. Not hidden,
not greyed out, not in a collapsed panel — **not sent**.

**The moment the last move is played**, the panel unseals in place:

```
├──────────────────────────────────────────────┤
│  You lost. The game turned on move 23.       │
│                                              │
│  Your knight on f5 had nowhere to go after   │
│  g4, and you had seen that square before.    │
│                                              │
│  [ See what happened ]   [ Play again ]      │
└──────────────────────────────────────────────┘
```

The headline waits for real analysis rather than guessing — if Stockfish has not finished
yet it reads "Reading your game…" and fills in, typically inside two minutes (measured
work time 1.4 min median, 78s observed 2026-11-25).

---

## 3. In scope (V1)

- **`/play/online`**: pick one of 10+0, 10+5, 15+10; create a Lichess seek; wait for a
  pairing. Rapid only — the safest reading of the Board API restriction, and the same set
  Chessiro offers.
- **A live board** on our site driving a real Lichess game: our moves posted to Lichess,
  their moves and clocks streamed back, clock display, draw offer, resign, opponent info,
  and an honest connection indicator.
- **OAuth scope upgrade to include `board:play`**, with a one-time "reconnect your Lichess
  account" prompt for the 23 already-connected users. Existing scopes keep working for
  import; a user who declines keeps everything they have today and simply cannot play here.
- **A sealed review panel** that receives no position data until Lichess reports the game
  is over, then opens in place on the finished game.
- **A hard structural guarantee that no engine output can reach a live game.** Not a
  feature flag — a flag that flips the wrong way marks real accounts as cheats.

  **Revised 2026-11-25 by the audit (see section 7).** There is no single place that
  serves coaching data: **163** endpoints can put a client-supplied position in front of
  the engine, across 25 route files, and there are 86 separate `db.games.find_one` sites
  with no shared loader. A per-route guard over 163 endpoints would be forgotten the first
  time someone writes the 164th.

  So the guard sits **above the route table and fails closed**: middleware that, while the
  authenticated user has a live Lichess Board-API game, refuses every `/api` path except a
  small, hand-reviewed allowlist of what playing itself requires (move, stream, resign,
  draw, auth). Default-deny means an endpoint written next month is covered by doing
  nothing. During a live Lichess game, our engine does nothing for that user at all —
  which is both the rule and the simplest thing to verify.

  **BUILT 2026-11-25**, before any board code. `backend/services/live_play_guard.py`:
  `PLAY_ALLOWLIST` (10 paths), `is_blocked_during_live_game`,
  `user_has_live_lichess_game`, and `LivePlayGuardMiddleware` registered in `server.py`
  *before* `CORSMiddleware` — `add_middleware` prepends, so CORS ends up outermost and
  wraps the guard. That ordering is deliberate: a 403 that CORS does not wrap reaches the
  browser as an opaque CORS failure instead of the sentence explaining why coaching paused.
  Verified: CORS index 0, guard index 1.

  Three properties worth recording because each was a real decision:

  - **It costs nothing when nobody is playing.** An in-process set of user_ids is checked
    first; when it is empty the middleware returns having done no I/O and resolved no
    session. Sound only because the backend runs exactly one uvicorn worker
    (`docker/supervisord.conf:15`, `Dockerfile.backend:56`, neither passing `--workers`).
    If that ever becomes multi-worker the set stops being coherent and the guard must move
    to a shared store — the durable `lichess_live_play` row exists for that reason.
  - **A restart mid-game does not unguard the player.** `load_live_players_from_db` runs at
    startup, because a deploy during somebody's game is the quiet way to get them marked.
  - **It is keyed on the game, never on a flag.** A row exists only between the game
    starting and ending.

  Tested two ways, 20 tests, all passing: the structural gate
  (`test_no_coaching_during_a_live_lichess_game.py`, 7) and a behavioural suite
  (`test_live_play_guard_behaviour.py`, 13) that drives the ASGI middleware with a fake
  inner app and fake db. The behavioural suite covers the opposite failure too — a
  bystander is never blocked, nothing is blocked when nobody is playing, CORS preflights
  pass, and the guard comes off when the game ends — because a guard that fires too widely
  takes the product down for everyone.

  **Mutation-checked**, since a passing test proves nothing until it can fail: deleting
  `_normalise` and stubbing `is_blocked_during_live_game` to `False` were both caught. The
  first mutation initially *survived* `test_a_trailing_slash_does_not_open_a_hole`, which
  turned out to be satisfied by default-deny whether or not normalisation existed — that
  test was rewritten to assert the half that can actually fail (an allowlisted path with a
  stray slash must still let the player move, or they lose on time).
- **A `User-Agent` and referer that identify us honestly**, so that if we ever do break the
  rule Lichess can find us — and so we never look like a client trying to hide.

## 4. Explicitly out of scope (V1)

- **Any in-game coaching, hint, evaluation, arrow, best move, opening name, or "you are
  worse in this line".** Permanently out for live Lichess games, not deferred. The
  spec's words are *"any kind of outside help"*, and we do not get to decide how broadly
  Lichess reads that.
- Blitz and Bullet. The spec allows Blitz for direct challenges only, not pool seeks;
  adding it means two different rules in one UI for a marginal gain. Revisit after V1.
- Friend challenges and a shareable game link. Wanted, but each is a separate Lichess
  endpoint and its own state machine.
- Playing our Maia bots through Lichess. We host Maia ourselves already; routing it
  through Lichess buys nothing and lands in bot-account territory.
- Tournaments, arenas, correspondence games, takebacks, berserk.
- Rematch as a Lichess rematch. "Play again" in V1 starts a fresh seek.
- Chat with the opponent. Moderation we cannot staff.
- Mobile layout beyond "it works at phone width".
- Replacing Play with Coach. It stays exactly as it is; that is where coaching during a
  game is legal, because we are the opponent.

## 5. Success criteria

The point is never the playing. So the criteria measure what happens *after* the last move.

- **Primary, behavioural:** of games played through our board, the share where the player
  opens the review **in the same session**, versus the baseline for games played on
  lichess.org and picked up by the watcher. If play-through does not beat it, this feature
  has no reason to exist and should be removed, not iterated.

  **The baseline is now measured, 2026-11-25** —
  `backend/scripts/measure_review_open_rate.py --days 14`, run on the prod host. Over the
  14 days to 2026-11-25: 2,385 games imported by 33 users, 19 distinct reviews opened, of
  which 10 were internal accounts, 9 were real users across 8 people, and **4 were real
  users opening the same day the game was imported — 3 people: `pr0xladno`,
  `dhirajawasthi2015`, `Aress Amr`**.

  That number is small enough to change what this section means. Three people is not a
  population you can beat a rate against; a board that lifts 3 same-day opens to 5 is
  indistinguishable from noise. Before the board is worth building, either the watcher
  has to move this number on its own over a few weeks, or the audience has to grow.
  Building a surface that risks engine-marking real Lichess accounts, for three users who
  already open their reviews, is the wrong order of work — and the first two of those
  three are exactly the users the watcher already serves.
- **Zero engine marks.** Any ChessGuru user receiving a Lichess engine mark during this
  build is a stop-everything event: pull the surface the same day, then diagnose.
- A game started on `/play/online` reaches a real opponent within 60s at 10+0, or tells the
  player plainly that nobody is available.
- No game is ever lost to our infrastructure: a deploy, a restart or a dropped stream
  mid-game must leave the player able to finish on lichess.org with their clock intact.
- Review open to within 2 minutes of the last move (today: 1.4 min median analysis work).

## 6. Open questions

- **Does a sealed panel reading "no help while you play" itself count as outside help?**
  I believe plainly not — it contains no information about the position. Not verified with
  Lichess. **Unblocking step:** ask `contact@lichess.org` before shipping, and quote the
  exact panel text in the email. Their answer is also the moment to ask whether showing
  the opening *name* is acceptable, since that is the first thing we will want.
- **What happens to a live game when we deploy?** One uvicorn process, no `--workers`
  (`docker/supervisord.conf:15`), and every deploy restarts it — so any in-memory stream
  state dies mid-game. **Unblocking step:** decide before coding whether the stream is
  resumable from Lichess's own state on restart (it should be: their event stream replays
  current games), and prove it by deploying during a test game.
- **Will the 23 existing users reconnect?** Honestly, probably not: 73 of 82 were
  one-and-done. **Unblocking step:** none that precedes the build. Accept that V1's real
  audience is Mohit plus new sign-ups, and do not size the build on 23 users converting.
- **Can a brand-new user sign up for Lichess from inside our app?** No, and this is
  settled: there is **no account-creation endpoint** in the Lichess API (searched the full
  `paths:` block of `doc/specs/lichess-api.yaml`), and lila's `conf/routes` — read in full
  — exposes signup only as web form routes, `GET /signup` → `controllers.Auth.signup` and
  `POST /signup` → `controllers.Auth.signupPost`. The account API is read-only apart from
  preferences and kid mode. Nothing in those sources *forbids* third-party signup; there
  is simply no mechanism, and we must never handle someone else's Lichess password.
  What works instead: our existing OAuth connect already sends them to Lichess's own
  authorize page, which requires login and offers sign-up there. **But Lichess requires
  email confirmation** (`GET /signup/confirm/:token`), so a brand-new user cannot go
  sign up → play in one unbroken session. Anyone arriving without a Lichess account has a
  mandatory detour through their inbox. **Unblocking step:** none needed to build, but the
  `/play/online` empty state must say this plainly rather than bouncing them to a page
  that looks broken.
- **Is 10+0 Rapid?** The spec names the categories but does not map clock times to them,
  and the FAQ page refuses automated fetches. Chessiro ships 10+0, which is evidence but
  not authority. **Unblocking step:** confirm from `lichess.org/faq#time-controls` by hand
  before the time-control list is final.
- **Does our own `/play-with-coach` coaching leak into a Lichess game by sharing a route?**
  Must be answered by reading the coaching routes, not assumed. **Unblocking step:** part
  of pre-code requirements below.

## 7. Pre-code requirements

- [ ] **Mohit signs off on this document.** Nothing else in this list matters first.
- [ ] Email to `contact@lichess.org` sent, quoting the in-game panel text verbatim, asking
      (a) whether a sealed panel is acceptable, (b) whether the opening name is, and
      (c) to be added to `GameStreamByOauthOrigin.allowedClients`. A reply is **not** a
      blocker for a bare board; it is a blocker for anything beyond it.
- [x] **Done 2026-11-25.** Every backend route that can put a client position in front of
      the engine is enumerated: **163** endpoints over 25 files (30 in `coach_play.py`, 27
      in `coach.py`, 13 in `training_advanced.py`). Worst cases, both live today:
      `POST /api/best-moves` (`routes/analysis.py:1174`) returns best moves for any FEN,
      and `POST /api/coach/line/move` (`routes/line_board.py:175`) plays any line at
      depth 16. **There is no single chokepoint** — 86 `db.games.find_one` sites, no
      shared loader — so the guard became middleware (section 3).
      *A first pass of this scan said 73. It was wrong: it searched only inside each
      handler and so missed `line_board.py`, whose handler calls a neutrally-named
      `_engine()` helper. The positive-control test caught that. The scan is now judged
      per module and is deliberately over-inclusive.*
- [x] **Done 2026-11-25.** The failing test is written before the feature:
      `backend/tests/test_no_coaching_during_a_live_lichess_game.py`. 6 tests fail on
      today's code naming the missing `services/live_play_guard.py`; the 7th — the
      positive control that the scanner still sees the known endpoints — passes, so a
      future green run cannot come from a broken scanner. It checks the guard against the
      **real** route table (787 `/api` paths on 2026-11-25), so coverage does not depend
      on a hand-kept list, and it includes the negative control that the guard is inert
      when there is no live game.
- [ ] 10+0's category confirmed by hand from the Lichess FAQ.
- [ ] A Lichess OAuth app registered with `board:play`, and the consent screen read and
      screenshotted — the user sees what we ask for, and we should know what that says.
- [ ] Decision recorded on whether `docs/play_on_site_scope.md` is closed as superseded.

---

## 8. Play with Coach 2 (added 20 Dec 2026)

Mohit, 20 Dec 2026: they do not want the old Play with Coach screens, they love Play with
Coach 2, and a student must be able to play Lichess games from it.

**What the student sees.** The start screen has one more choice, "Play on Lichess". It opens
the same room with the same board: pick a time, pick Rated or Casual, press "Find an
opponent". During the game there are the board, two clocks, the moves, Draw and Resign, and
one line that says why the coach is quiet. When it ends: the result, and one button, "Look at
it with your coach".

**Rules it keeps.**
- The Lichess room is a page of its own (`pwc2/LichessRoom.jsx`, chosen in `pwc2/index.jsx`).
  Opening it takes the coach's page away, so nothing from a coach game can be left on screen.
- The app's menu is not drawn during the game. It can hold a word about recent games.
- The guard's allowed list did not change. After a reload the page asks only
  `/coach/play/live/state`, and opens on the game.
- A student with no Lichess account is sent to connect, and comes back to the same place
  (`?next=play_2`, a fixed name; anything else goes to Settings, as before).

**Not in this step.** Version 2 for every student. It is still open to the page-two accounts
only. Everyone else keeps the old page, which now also opens on a running game after a reload.

**Known limit, old and unchanged.** A pawn that reaches the last rank always becomes a queen.

## Appendix: what I got wrong, recorded on purpose

Earlier on 2026-11-25 I told Mohit that playing through Lichess was effectively closed to
us because Lichess "auto-marks our users as engine cheaters by referer domain". That was
wrong in the part that mattered. The spec explicitly supports third-party clients; the
referer regex targets *domains that provide engine help*, not third-party domains as such;
and Chessiro ships the feature in the open. The correct constraint is narrower and
sharper: **no engine-derived help may reach a live Lichess game**, on pain of a mark
against the player, not against us. The memory note
`project_lichess_board_api_forbids_in_game_coaching.md` overstated this and must be
corrected to say exactly that.
