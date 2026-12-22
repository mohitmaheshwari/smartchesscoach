# Player trait cards ("you play fast when you are ahead")

Board task **K16**, queued since 16 December, blocked as "paused until the
foundation review (K18)". Mohit lifted the pause on 22 December: *"go ahead
build this"*.

The one-line version: the coach tells a student one true thing about **how
they play**, proved from their own games, and never as a permanent label.

---

## 0. Existing surfaces audit (done before anything else)

**What already tries to do this**

| Where | What it does today |
|---|---|
| `services/behavioral_coaching_layer.py` | Has `PlayerProblemType.IMPATIENT` and 3 siblings. Wired to `routes/coach.py:3045`, `:3352`, `routes/openings.py:1302`. |
| `services/player_identity.py` | Stores a behaviour profile per player. |
| `services/behavioural_stats.py` | Measures behaviour from stored moves. No defaults: every value is measured or `None`. |
| `pages/MyCoach.jsx` | The page where "what the coach knows about you" already lives. |
| `quick_tag_registry.py` | Student-facing phrases, including "I was impatient in the conversion". |

**The overlap is total — and the existing one is broken.** Three files in the
repo record the same fault: the behaviour layer diagnoses **53 of 57 eligible
players as nothing at all**, and the other 4 identically. The reason is not
subtle. Every gate it opens reads a field that was never measured and still
holds the value its dataclass was born with — 10.0, 15.0, 8.0 for move times,
0.5 for post-blunder accuracy — the same numbers for every player in the
system. The real median middlegame move is 5.1 seconds, so the hard-coded 15.0
is three times the truth.

(That paragraph is the code's own note, confirmed by reading the files. It has
not been re-measured against production in this task.)

**Decision: EXTEND.** No new detector, no new store, no new page.

- Read from `behavioural_stats`, which already measures the right things.
- Keep it out of the 56 behaviour detectors entirely. Task K05 found that
  **none of the 56 is graded and several run backwards on real players**.
  A card built on those would repeat the badge mistake with worse words.
- Surface on `MyCoach.jsx`, which is already the place for this.

---

## 1. What it is

The coach notices one habit in how a student plays — rushing, or going loose
when they are winning, or falling apart after one mistake — and says it to
them in their own games' terms. It is evidence, not a personality test. If
the games do not prove it, the coach says nothing at all.

It is deliberately **not** a label the student wears. Mohit's rule, 15
December: the coach may name behaviour when the games prove it, said as *"in
your games you…"*, never as *"you are an impatient player"*.

## 2. What the user sees

On My Coach, at most one card:

```
┌───────────────────────────────────────────────┐
│  WHAT I NOTICED                               │
│                                               │
│  You move fast. In your last 10 games,        │
│  4 moves in every 10 took under two seconds.  │
│                                               │
│  Most of your mistakes came from those.       │
│                                               │
│  [ Show me the moves ]   [ That's not me ]    │
└───────────────────────────────────────────────┘
```

Rules for the words:

- Always a number from **their own last 10 games**.
- Never a noun for the person. "You move fast", never "You are impatient".
- "Show me the moves" opens the actual moves. The claim must be checkable.
- "That's not me" is a real control: it hides the card and records the
  disagreement.
- If nothing is proved, the card does not render. No filler.

## 3. In scope (V1)

- One trait at a time, the strongest one only.
- Three candidate traits, all already measured by `behavioural_stats`:
  `impulse_rate`, `mistake_rate_when_winning`, `mistake_rate_after_mistake`.
- A **bar** per trait: a minimum number of games, a minimum number of moves,
  and a threshold the student must actually be above.
- "Show me the moves": the moves behind the claim, from `move_observations`.
- "That's not me" recorded against the student.
- Renders nothing when the evidence is thin. `None` is a supported answer.

## 4. Explicitly out of scope (V1)

- The 56 behaviour detectors. Not graded (K05). Not used here.
- `behavioral_coaching_layer`'s existing `IMPATIENT` gates. Left alone; this
  does not read them and does not fix them.
- Any permanent label stored on the player.
- More than one card at a time.
- Play with Coach changing its play because of the trait. That is the rest of
  K16 and comes after the card is trusted.
- Predicting the future ("you will blunder here").

## 5. Success criteria

The badge lesson, applied before a line of UI: **a card that everyone gets
says nothing.**

Measured 22 December on the foundation cohort, local and anonymised, using
the real `behavioural_stats` over each student's last 10 games. **11 students**
— S08 was dropped because 24 of its 24 games are S01's games move for move.

| trait | lowest student | highest student | spread |
|---|---|---|---|
| moves under two seconds | 3.2% | 58.4% | **18×** |
| mistakes when winning | 11.6% | 35.6% | 3.1× |
| mistake right after a mistake | 15.8% | 44.2% | 2.8× |

One student returned `None` for "when winning" — not enough winning positions
— which is the design working, not a gap.

**The habit holds still.** Each student's "moves under two seconds" was
measured over two separate windows of ten games, with no overlap. The two
windows agree at **correlation 0.94**, and the average student moved only
**4.3 percentage points** between them. The fastest stayed fastest (58.2% then
58.4%); the most careful stayed most careful (1.5% then 3.2%). So this is a
habit worth naming, not a mood that would make the coach look blind a week
later.

So V1 succeeds if:

1. No trait fires for more than **two thirds** of students. (Today's spread
   says this is achievable; the badges failed exactly here at 95–100%.)
2. Every card fired can show its moves, and a hand check of 20 agrees with
   the claim.
3. "That's not me" stays under **1 in 5** cards shown.

## 6. Open questions

- **Question:** Where is the bar for each trait?
  **Why unresolved:** This is the badges question again, and it is Mohit's
  call, not a number to pick from the gut.
  **Unblocking step:** the table in §5 is the histogram; he crosses a line.
- ~~**Question:** Does the trait hold still?~~ **ANSWERED** 22 December:
  correlation 0.94 across two separate 10-game windows, mean move 4.3 points.
  It holds.
- ~~**Question:** Is the cohort 12 students or 11?~~ **ANSWERED: 11.** S08
  carries S01's games. Worth recording how that nearly went wrong: S01 and S08
  have different account ids and share **zero** game ids, so an id-based check
  says "different people" and is simply wrong. The games are the same games
  under different ids — only comparing the moves shows it.

## 7. Pre-code requirements

1. ~~Section 0 audit~~ — done above. EXTEND.
2. ~~Evidence that the trait separates students~~ — done, §5.
3. ~~Stability check~~ — done, §5. Correlation 0.94.
4. **Mohit sets the bar per trait** (§6, question 1). OPEN.
5. Mohit signs off on this document. OPEN.

Nothing a student can read ships before 4.
