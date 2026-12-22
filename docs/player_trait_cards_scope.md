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
│  You move very fast. In most games you play   │
│  before you have looked.                      │
│                                               │
│  Many of your mistakes come from those        │
│  quick moves.                                 │
│                                               │
│  Before you move, stop once and ask what      │
│  just changed.                                │
│                                               │
│  [ Show me the moves ]   [ That's not me ]    │
└───────────────────────────────────────────────┘
```

**Corrected 22 December, twice, during the build.** The first draft of this
mockup broke two rules and both are now locked by tests:

1. It printed numbers at the student ("4 moves in every 10"). Mohit's standing
   instruction is **no number, ever, in anything a player reads** — a
   percentage turns coaching into a report card. The rate now chooses the
   sentence and stays out of it.
2. It said "Most of your mistakes came from those" to everyone. Measured, that
   is **false for ten of the eleven students**: the share of each student's
   mistakes that were played fast runs 0, 0, 5, 10, 10, 11, 12, 17, 22, 29,
   51 percent. One student who clears the speed bar sits at ten. That sentence
   is now gated on its own measurement and simply left out otherwise.

Rules for the words:

- Measured from **their own last 10 games**, and the number never rendered.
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

- ~~**Question:** Where is the bar for each trait?~~ **ANSWERED 22 December.**
  Mohit set it: the card appears at **30%** and does not leave until the
  student drops below **20%**, over at least 10 games. Two lines, not one,
  because the week-to-week wobble (4.3 points) is bigger than the gaps between
  neighbouring students, so any single line has somebody sitting on it. Tested
  over 5 cut points x 11 students: a single line at 33% moved two students'
  card state, at 25% moved one, two lines moved none.
  **And only one trait ships.** The other two are too bunched to draw a line
  in — 11.6 to 35.6 and 15.8 to 44.2, both smooth, no break anywhere. They
  stay measured and silent.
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
4. ~~Mohit sets the bar per trait~~ — done 22 December, §6. 30% on, 20% off.
5. ~~Mohit signs off~~ — done 22 December ("go").

All gates closed. Built the same day:
`backend/services/player_trait_card.py`, wired into the existing `/my-coach`
payload, rendered by `frontend/src/components/coach/NoticedCard.jsx`. No new
page, no new collection, no new coach-memory event type: the card's state
lives in `coaching_topics` under `trait_moves_fast` using `presented` and
`dismissed`, which that store already knows.

Run against the real cohort, it gives the card to **4 of 11** students and
says nothing to the other seven. The one student at 58% gets the stronger
wording and the mistake sentence; the other three get neither.
