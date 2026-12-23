# The end-of-game card: the coach is in the room

Mohit, 2026-12-23, looking at the card after beating Mina2424:
**"this ux SUCKS / it should be quick on the review and some things from coach"**.

He then chose the shape himself from a mockup: **"Coach speaks, then fills in."**

---

## 0. Existing surfaces audit

| Surface | What it already does | Overlap |
|---|---|---|
| `ResultModal` in `components/coach/LiveGameSurfaces.jsx` | The card in the screenshot: headline, reason, two rating rows, "Look at it with your coach", New game, Look at the board. **No coaching content of any kind.** | This IS the surface. We extend it. |
| `ResultCard` in the same file | The same thing inline in the sidebar rather than over the board. | Shares `ReviewAction`, so a fix there lands on both. |
| `/game/:gameId` (LabV2 → GameDecryptionV5) | The full review, with the coach. | No overlap: it is where the card SENDS you. Piece 3 pulls its first finding forward, it does not rebuild it. |
| `unified_pwc_coaching_2.py` postgame summary | Postgame words for a **coach** game. | Not reused: it is another window's file and a Lichess game has no coach session. |

**Decision: EXTEND `ResultModal` / `ResultCard`.** No new page, no new store, no new collection.

Checked at the same time, and worth writing down: when a Lichess board game ends,
`lichess_board_play._finish` fetches the result and rating from Lichess, stores the
rating, and releases the guard. **That is all. No coaching is produced anywhere.**

## 1. What it is

The moment a live Lichess game ends, the coach says something true about *that*
game, straight away, from the board alone. The real finding from the engine then
appears on the same card when it is ready, without the student clicking anything
or watching a spinner that has quietly given up.

## 2. What the user sees

```
┌──────────────────────────────┐
│          You won             │
│        by checkmate          │
│                              │
│  bhutramohit   1451  ↑7      │
│  Mina2424      1467          │
│                              │
│  ♞ "Nice finish. You mated   │   <- piece 1, instantly, board only
│     him with the queen and   │
│     rook together."          │
│                              │
│  ··· reading your game ···   │
│      ↓ (when the engine lands)│
│  ♞ "One thing though — you   │   <- piece 3, from the stored review
│     left the knight hanging  │
│     on move nineteen."       │
│                              │
│  [ Show me that move  → ]    │
│  [ New game ] [ The board ]  │
└──────────────────────────────┘
```

When the wait really is unreasonable, the spinner is replaced by one honest line:
*"This one is taking a while. It will be on your Games page."*

## 3. In scope (V1)

**Piece 2 — the wait (built first, because it is the measured cause).**
- The room keeps asking where the review is, backing off (3s, then 5s, then 15s)
  for up to ten minutes, instead of stopping dead after about sixty seconds.
- The answer may never go from ready back to not-ready, on either side.
- `/live/review` prefers a copy that has been READ over one that merely belongs
  to the caller, and the sibling lookup no longer takes an arbitrary row.
- When ten minutes pass, the card says where the game will be.

**Piece 1 — the coach's first words.** One or two sentences, chosen by facts the
board alone proves (how it ended, which side delivered it, the opening from the
local openings file). No engine, no model, no network, no digits.

**Piece 3 — the finding fills in.** The first finding from the **stored,
already-checked** review appears on the card when the analysis lands, and its
button opens that game's review at that moment.

## 4. Explicitly out of scope (V1)

- No model-written chess anywhere. Piece 1 is templated from board facts; piece 3
  quotes what the review already stored.
- No new collection, no new endpoint for coaching content.
- Nothing on the card while a game is live. The card does not exist then.
- The duplicate-account problem (see §6) is reported, not fixed here.
- Chess.com games and coach-vs-engine games keep their current card.

## 5. Success criteria

- A student who has just finished a game is never shown a spinner that has
  stopped asking. Held by test, not by review.
- The review answer never moves backwards. Held by a timeline test replaying the
  four real imports of `oywlkXd3`.
- The card carries at least one true sentence about the game within one render of
  the game ending, with no network call.
- No digit reaches any sentence the student reads. Held by test.

## 6. Open questions

- **Four ChessGuru accounts share the lichess handle `bhutramohit`.** Is that
  intended? The coordinator is asking Mohit. Measured cost across those four
  accounts: 985 distinct Lichess games are stored as 1,944 copies; 387 games are
  held more than once; 244 are held four times; and **403 duplicate copies were
  engine-read**. Unblocking step: Mohit's answer. Not fixed here.
- **Which stored field piece 3 reads.** To be shown to the coordinator before
  piece 3 is built, per their condition.

## 7. Pre-code requirements

- [x] The real wait is measured on prod, not guessed (`oywlkXd3`, 2026-12-23).
- [x] Mohit chose the shape from a mockup and gave the live read.
- [x] The coordinator approved the plan and set the order: piece 2, then 1, then 3.
- [ ] The source field for piece 3 is agreed with the coordinator.
