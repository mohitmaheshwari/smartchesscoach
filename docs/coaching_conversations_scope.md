# Scope: Intelligent Coaching Conversations

**Status:** AWAITING SIGNOFF. No code written.
**Supersedes:** `docs/coaching_loop_closure_scope.md` (paused). What survives from it is
listed in §1.10.
**Date:** 2026-12-08
**Governing document:** `CHESSGURU_CONSTITUTION.md`

You said the questions feel like a questionnaire. They are one. I found the file.

---

## 1. Inspection — the ten questions answered

### 1.1 Why do the current reflection questions feel static?

Because they are a fixed menu of about ten answers with the position's nouns substituted
in. `backend/quick_tag_registry.py`, 788 lines, header verbatim:

> *"Quick Tag Registry — Config-Driven Tag Generation. All quick tags are defined in
> config with predicates. This allows adding new tags without changing logic. Tags are
> adapted by rating band."*

A `TAG_DEFINITIONS` dict holds the tags; `reflect_predicates.evaluate_predicate` tests
each against `BoardFacts`; the surviving ones are ranked by a fixed priority integer and
the top few are rendered. The complete vocabulary a student can ever select from is:

`thought_piece_safe`, `thought_protected`, `chose_attack_over_safety`, `missed_capture`,
`missed_check`, `ignored_forcing_sequence`, `played_fast`, `none_of_these`, `not_sure`.

Nine options. Across a thousand games. The labels vary with the position — *"I did not
notice the knight on a3 attacking my knight on c2"* — which is why it looks personalised
and still feels like a form. **The nouns change; the thought does not.**

Three further reasons it reads as an assessment rather than a conversation:

1. **`"input_mode": "options_only"` is a hardcoded string literal** at
   `backend/services/game_review_contracts.py:673`. There is no other mode. The student
   cannot type, cannot play a line, cannot decline into an explanation.
2. **It only ever fires on mistakes.** Every predicate is gated on the move being a
   blunder or a mistake. A good move, an interesting choice, a fine idea badly
   calculated — none of them can start a conversation. The system is structurally
   incapable of the thing in your §6.
3. **The interaction terminates.** One prompt, one tap, no follow-up, and nothing reads
   the answer afterwards (§1.8).

### 1.2 Are they generated deterministically, through AI, or a combination?

**Deterministically, with zero AI involvement.** No LLM call exists anywhere in the
reflection path. The AI services in the repository (`v5_llm_polish.py`,
`v5_llm_narrator.py`, `llm_caption.py`) sit in the *caption* pipeline, not this one, and
they are deliberately restricted — `v5_llm_polish.py` header:

> *"LLM as COPYWRITER, not chess engine… all chess content comes from the deterministic
> detector layer upstream. Output must contain only chess nouns present in the structured
> facts or the base caption. A verifier post-check enforces this."*

That restriction is correct and I am not proposing to remove it. §3 below explains how
contextual questions fit *inside* it.

### 1.3 What chess context is available when selecting a question?

Far more than the current question uses. Per move,
`game_analyses.stockfish_analysis.move_evaluations[]` already stores:

| field | content | coverage on his moves |
|---|---|---|
| `candidates` | `[{move_san, eval_cp}, …]` — the alternatives, with evals | **2.0% only** |
| `opp_replies` | the opponent's options with evals | present |
| `pv_after_best` / `pv_after_played` | both continuations, up to 12 ply | present, sparse on quiet moves |
| `eval_line_played` | the line actually entered | present |
| `threat` | the refutation, by name | present |
| `human_policy_top_san` / `_top_pct` | **Maia: what a player at his level would most likely play, with a probability** | broad |
| `best_move`, `cp_loss`, `eval_before`, `evaluation` | the basics | 100% |
| `is_brilliant`, `is_sacrifice`, `is_turning_point`, `best_is_only_move` | the "worth appreciating" flags | present but defective (§1.3a) |
| `prophylaxis_gap`, `cognitive_gap`, `gap_evidence` | inferred themes | present |

Plus, from `move_observations`: `time_spent_seconds` (92.1% coverage),
`time_left_seconds` (95.3%), `destination_safety_exact` with a real eligible/miss
denominator, `opponent_previous.created_threat`, and the position's `fen_before`.

So your §7 list is almost entirely already on disk. **The deterministic layer is not the
bottleneck. The question selector simply ignores nearly all of it.**

#### 1.3a Two measured defects in that layer that affect this experience

Measured over **8,625 of his own moves** across 300 games:

- **`candidates` is empty on 98.0% of moves.** Only 2.0% carry two or more; only 0.9%
  are close calls within 50cp. Your §6 conversation — four reasonable moves, student
  picked the quiet one — is currently impossible on 98% of positions. This is the one
  genuinely missing capability (§5.1).
- **`is_brilliant` does not mean brilliant.** 93 flagged moves; the median Maia
  probability of the top move in those positions is **81.4%**; 35.2% are positions where
  the top move is ≥90% obvious; and in **86.0%** of them the move he played *is* the move
  Maia says his peers would play. Examples: `Rxe5` (Maia 99.7%), `Qxc8` (97.3%),
  `Rxg3` (97.1%). Appreciating those would be worse than silence — he would know we were
  flattering him.

**On replacing it (revised 2026-12-08, product owner's §6).** I had proposed a Maia-rarity
filter — low `cp_loss`, low `human_policy_top_pct`. **That is rejected, correctly: rarity
is not quality and not instructional value.** A move only his peers wouldn't find may
still be worth nothing to teach. Maia stays useful as one signal that a decision is
*potentially interesting*, never as the basis for praise.

The approved criterion for appreciation is **relevance to this student's own history**: a
good move deserves a word when it shows him doing something he previously got wrong —
applying an earlier lesson, or handling a situation that used to cost him. `coach_memory`
and his own prior reflections already hold what that is. See §5.4.

### 1.4 Can the existing AI reason about the chosen move and reasonable alternatives?

The *reasoning* exists and is deterministic, not AI — and it is better suited to this
than an LLM would be. `backend/services/move_reasoning.py`:

> *"Every explanation surface in this repo answers 'what is true of this move'. None of
> them answers 'what is true of this move AND NOT of the move the engine wanted'. Those
> are different questions, and only the second one is a reason… A finding that survives
> after the better move describes the position; the player would have met it either way,
> so it cannot be why their move was worse."*

That differential test is exactly what your §6 requires. And
`backend/services/contrastive_reasoner.py` is a ranked bank of contrastive questions with
CAUSE / EVIDENCE / SYMPTOM tiers.

**Two things block it from doing §6 today:** it is wired only to mistakes, and on 98% of
moves there is no alternative stored to contrast against.

### 1.5 Can it decide that no question is necessary?

**Partly — and the better half already exists.** `contrastive_reasoner.py`:

> *"A question returns evidence or nothing. Nothing is a valid answer; a question that
> cannot prove its claim stays quiet rather than guessing."*

That is claim-level silence, and it is the right instinct already in code. What does
**not** exist is interaction-level silence: a grep for `should_ask`, `worth_asking`,
`stay_silent`, `skip_question`, `suppress_question` across `backend/services/` and
`backend/routes/` returns **nothing**. Today, if a predicate fires, a question is asked.
Your §5 ("Do not ask questions merely because a detector fired") has no mechanism.

### 1.6 Can students demonstrate their thinking on the board?

**Yes — this is live and it is the most under-used thing in the repository.**
`backend/routes/line_board.py`:

> *"Play any line on the review board. POST /api/coach/line/move — one student move and
> the engine's answer, with words from board facts. POST /api/coach/line/why — the why
> button's sentence for a student move the first call called a mistake. A line must start
> from a position the game reached: the endpoint is a coach for the player's own games,
> not a free engine for any position."*

So the student can already play out the continuation they had in mind and get answered
move by move. Your §9 "board-based responses" is **built**. It is simply not connected to
the question.

Also live: `reply_check.py`, where the student plays his intended move, names the reply he
expects, and rates the position — all recorded before being shown anything. He has used
it 14 times.

### 1.7 Can existing interfaces support natural-language responses?

**Yes, but pointing the wrong way.** `backend/routes/coach.py:2588`, `POST /coach/ask-move`
accepts free text — *"why Na5 and not Nf5?"* — parses the move, compares with Stockfish,
explains the difference, and logs a `thinking_pattern` to `question_insights`.

So free-text *student asks coach* exists. There is no path for *coach asks student* in
text, because `input_mode` is the hardcoded literal in §1.1.

For chess specifically I think the board channel (§1.6) is the better primary answer and
free text the fallback — a student showing you the line they intended tells you more than
a sentence about it, and it cannot be misparsed.

### 1.8 Can a response meaningfully change the next coaching interaction?

**No.** The only consumer of a stored answer is `backend/routes/player.py:2261`, feeding
`/progress/player-profile`, which tags a weakness `accepted_by_player: true` and
deliberately preserves the disagreement with the detector. That is good design and it is
display only. Nothing selects a question, an exercise, a coach line, or a practice
position from what the student said. `accepted_cause_service.py` states it plainly:
*"Nothing reads which option they chose."*

### 1.9 What is the smallest change required to demonstrate this experience?

§5. Four changes, one of which is deleting a hardcoded string.

### 1.10 Which parts of the previous proposal remain useful?

| previous item | verdict |
|---|---|
| A reader for stored student answers | **Keep.** Still the core. |
| `coach_memory.student_stated_causes` | **Keep**, widened to hold the coach's tentative interpretation and what to explore next (your §11). |
| `fen` on `puzzle_attempts` | **Keep.** Still the only way to observe practice. |
| "Don't re-ask an answered question" | **Superseded.** The problem was never repetition; it was that the question is a form. Fixing the form makes this a side effect. |
| Quoting the answer back on the card | **Keep**, but it is now the *second* interaction, not the first. |

---

## 2. Three real positions — the demonstration

Every chess claim below was verified with python-chess on the stored FEN, independently
of the detector that produced it. Where I could not verify a claim I say so.

### 2.1 A meaningful mistake — `Rh8+`

```
FEN  r1b2rk1/ppp1n3/4p1p1/5nQR/2B1q3/2P5/PBPP1PP1/2KR4 w - - 1 17
```
**Verified from the database:** `eval_before = +624`, `cp_loss = 807`,
`evaluation = blunder`, `best_move = Bd3`, `threat = Kxh8`,
`pv_after_best = [Qc6, Ba3, Re8, Rdh1]`, Maia's top move `Bd3` at **17.9%**.
Time spent: **90.8 seconds**.

**Verified on the board:** White to move, 40 legal moves. He is **down 200cp of material**
and **winning by +624** — a real sacrificial attack. `Rh8+` puts the rook on h8 with
**1 attacker, 0 defenders**; `Kxh8` takes it and material goes −200 → −700. And the best
move `Bd3` is itself attacked once and defended once — `Qxd3` *appears* to win a bishop.

**Corrected 2026-12-08, second pass.** The defender is the **c2 pawn**, not the `d1`
rook, so `Qxd3` is answered by `cxd3` and taking the bishop costs Black the **queen**.
`Bd3` is an **offer**, not a giveaway. The distinction matters because the two need
opposite coaching — a sacrifice has to be justified, an offer has to be declined — and
the code now computes them as two separate facts with two separate names
(`best_move_given_away_to` / `best_move_offered_to`,
`coaching_moment_facts._captures_of_the_moved_piece`). My own first unit test asserted
the wrong one and failed, which is how this was found.

**So the move that wins here looks like it gives away a bishop. That is why only 17.9% of
his peers find it.**

**What ChessGuru does today:** fires a `piece_safety` predicate, renders *"Move 17. Rh8+
— you moved your rook to a square the king could take,"* and offers the nine-item menu.
Accurate, and it teaches him nothing he did not already know the moment the king took.

**What an excellent human coach does:** notices he was *winning*, that he had sacrificed
material for an attack, and that the winning continuation was genuinely hard. Then asks
about the plan, not the blunder.

**Proposed interaction:**

> You were winning here — you'd given up material for the attack and it was working.
> Then you spent a minute and a half and played Rh8+. I want to know what you saw.
> **Play me the line you had in mind.**

*(the board is live; he plays Rh8+ and whatever he intended to follow)*

**Hypothetical student response A** — *he plays `Rh8+` then `Kxh8` then stops.*
> So you did see Kxh8. Then the check wasn't the point — what were you going for after it?

**Hypothetical student response B** — *he plays `Rh8+` `Kg7`, expecting the king to step
aside.*
> He does have that — Kg7 and Kf7 are both legal. But nothing of yours covers h8, so
> he can just take the rook, and he will. When you give material, assume he takes it and
> work out whether you're still better afterwards.
>
> The move that wins is Bd3, and I'd be surprised if you'd liked it: it looks like it
> just loses the bishop to Qxd3. Want to see why it doesn't?

**Verified for this exchange:** after `Rh8+` Black has exactly three legal replies —
`Kf7`, `Kg7`, `Kxh8`. h8 has **zero** white attackers, so `Kxh8` wins the rook outright
(Black's material +200 → +700). `Kf7` and `Kg7` leave material unchanged at +200.

Note what the correction bought: the honest line — *"he could decline, but he won't, and
you have to assume he takes"* — is **better coaching** than my original false claim that
the king had no choice. The student's expectation was not impossible, it was optimistic.
Those need different answers.

Response B is the one I would expect, given his `reply_check` record: he marked
`recognised: no` on **13 of 14** positions. He names a reply — 12 of 14 — but does not
register that the position is asking him a question.

**What the coach remembers:** that on move 17 of this game he had an attack and committed
to a check without establishing the forced reply; that the best move was counter-intuitive;
and *what he actually said*. Tentative interpretation: he does not verify that the
opponent's reply is forced before committing to a forcing move. Alternative still open:
he saw Kxh8 and misjudged the resulting position.

**Next interaction:** on the next forcing move he plays where the reply is forced and he
has not checked it, the coach asks the same question once more. If he answers the same
way twice, the interpretation firms up and the practice in §2.4 is offered. If he answers
differently, it is revised.

**When the coach stays silent:** if `cp_loss` is under about 50, or if `threat` is empty,
or if this is the third question this game. A coach who asks about every check is noise.

### 2.2 A good move with other reasonable choices — `Ba7`

This is your §6, and it works.

```
FEN  r2qk2r/2pb1pp1/p1n5/1pbNp2p/1P6/2P5/P1BP1PPP/R1BQ1RK1 b kq - 0 15
```
**Verified from the database:** `cp_loss = 32`, `evaluation = inaccuracy`,
`best_move = Bg4`, `threat = h3`,
`candidates = [Bg4 −52, Ba7 −83, Bd6 −88]` — three moves inside 36cp.
`pv_after_best = [Qe1, Qxd5, bxc5, Qxc5, a4, b4, Be4, Rd8]`.

**Verified on the board:** Black to move, 42 legal moves. **The c5 bishop is attacked by
the b4 pawn**, so something had to be done about it. Of the three candidates:

| move | which bishop | destination | attackers | defenders | what it does |
|---|---|---|---|---|---|
| `Ba7` *(played)* | **the attacked one, from c5** | a7 | **0** | **2** | retreat to the safest square on the board |
| `Bd6` | **the attacked one, from c5** | d6 | 0 | 1 | the other retreat |
| `Bg4` *(engine's choice)* | **the OTHER bishop, from d7** | g4 | 1 | 1 | ignores the attack and **counter-attacks the queen on d1** |

**Corrected and re-verified 2026-12-08.** My first description of this was wrong. `Bg4`
does not move the attacked bishop and does not "take the knight on d5" — it moves the
**d7** bishop to g4, where it **attacks the white queen on d1**, and leaves the c5 bishop
still attacked by `b4`. That is the whole idea:

- `Bg4 bxc5` — White grabs the bishop, **`Bxd1` takes the queen.** Black +600.
- `Bg4 Qxg4 hxg4` — White grabs the bishop, the h5 pawn recaptures. Black **+600**.
- `Bg4 Qe1` — White must move the queen, and *that* is the tempo Black needed; the engine's
  line then runs `Qxd5 bxc5 Qxc5` and Black has recovered everything.

So the concept is not "trade a bishop for a knight." It is **a threat to the queen
outranks a threat to a bishop — so answer his threat with a bigger one.** A real teaching
idea, and one I only arrived at by enumerating the position rather than narrating it.

**What ChessGuru does today: nothing.** `cp_loss` is 32 and no predicate fires. This
position — the single most revealing one of the three — is invisible to the product.

**What an excellent human coach does:** notice that of three roughly equal moves he chose
the one that makes everything safe, and ask whether that was a choice.

**Proposed interaction:**

> Your bishop on c5 was attacked, and you tucked it away on a7 where literally nothing
> can reach it. That's a fine move — I'm not correcting it.
>
> I'm curious about Bg4 instead — the *other* bishop, from d7. It ignores the attack on
> c5 completely and hits his queen. He has to deal with that first. And if he grabs the
> c5 bishop anyway, Bxd1 takes the queen.
>
> **Did you look at Bg4?**

**Hypothetical response A** — *"No, I just saved the bishop."*
> That's worth knowing. When a piece of yours is attacked, do you look at anything other
> than where to move it? A bigger threat of your own often answers it better than
> retreating does.

Working interpretation: when attacked, his search collapses to retreat squares. Testable,
and *not* the same as underconfidence — your §10 warning applies, and I am not labelling
a defensive preference as a weakness.

**Hypothetical response B** — *"I saw Bg4 but thought the queen just takes it."*
> Then your instinct was right and your calculation stopped one move early. Qxg4 hxg4 —
> you win the queen. That's a different thing to work on, and an easier one.

Two answers, two genuinely different coaching paths. **Neither is guessable from the
move, the clock, or any detector.** This is the clearest argument in the document for
asking rather than inferring.

**What the coach remembers:** at move 15 he had a safe retreat and a counter-attack and
chose safety; his stated reason; and whether the obstacle was *noticing* or *calculating*.
Explicitly recorded as a style observation under review, not a weakness.

**Next interaction:** the next time a piece of his is attacked and a counter-attack is
within 50cp, the coach shows both and asks him to choose *before* revealing — a
prediction, which is worth more than a retrospective question.

**When the coach stays silent:** if the alternatives differ by more than about 75cp (then
it is simply a mistake and belongs in §2.1), or if the retreat *is* the engine's
first choice. There is nothing interesting about a correct retreat.

### 2.3 An excellent move worth appreciating — **I could not build this, and that is the finding**

I tried three ways and failed honestly:

1. `is_brilliant` — unusable. 86.0% of flagged moves are what Maia says his peers would
   play anyway (§1.3a).
2. The Maia-rarity filter — found 86 real candidates, but on inspecting the best two
   (`Kc7`, `a4`) **I could not establish from stored facts why either move is good.**
   `Kc7`: the d5 rook it supposedly helps is not even attacked; board-verified, nothing
   changes about its defenders. `a4`: it does not prevent `b5` because Black has no
   b-file pawn, nothing of White's hangs, and nothing of Black's is winnable.
3. `best_is_only_move: True` combined with low Maia probability — **0 results in 500
   games.** The field is too sparse.

The reason is specific: on exactly these quiet strong moves, `candidates` is `None` and
`pv_after_played` is empty. `move_reasoning.py`'s differential test — the right machinery
— has nothing to difference against.

**So appreciation is the one part of your §6 that existing infrastructure genuinely
cannot support.** Not for want of a classifier. For want of two or three alternative
evaluations at the moment in question. That is §5.1, and it is the only new capability I
am asking for.

I would rather report this than write you a demonstration whose chess I cannot verify.

---

## 3. The division of labour — corrected 2026-12-08

### 3.1 My earlier formulation was wrong

I previously argued that the verifier need not apply to questions, because a question has
no truth value. **That is wrong, and the product owner caught it on my own example.** My
proposed question said *"after Rh8+, Kxh8 is forced — it's his only legal move."*
Enumerated: the legal replies are **`Kf7`, `Kg7`, `Kxh8`** — three, not one.

The interrogative form has no truth value. **Its premises do.** A question that embeds a
false chess claim is exactly as damaging as a false explanation, and arguably worse,
because the student has no reason to doubt a question. So:

> **Chess-fact verification applies to the premises of questions and to explanations
> alike.** There is no exemption for interrogatives.

That is why §5.3 makes the premise verifier the first thing built rather than an
afterthought.

### 3.2 The refined rule

The old rule — *LLM as copywriter, never chess engine* — was too narrow for a coach. The
refined division, per the product owner's §1:

| layer | responsibility |
|---|---|
| **Deterministic chess intelligence** | Establishes and *verifies* concrete chess facts: legal moves and replies, attackers and defenders, material outcomes, evaluations, candidate alternatives, threats, clocks. Nothing here is ever inferred by a model. |
| **AI reasoning — the coach** | Interprets those facts. Understands the student's decision. Connects previous observations and memory. Selects the teaching opportunity. Understands the student's reply. **Chooses between asking, explaining, demonstrating, appreciating and remaining silent.** |
| **The verifier** | Sits between them in both directions: every chess claim in whatever the coach says — question, explanation or appreciation — is checked against the fact package before it reaches the student. Failure falls back to the deterministic sentence. |

This is explicitly **not** "a deterministic question selector followed by AI wording."
The AI decides *whether there is anything worth saying*, *what kind of act it is*, and
*what it means* — then the verifier polices only the chess inside the words.

It needs no parallel reasoning engine: it is one prompt over a structured, verified moment
package, reusing the plumbing `v5_llm_polish.py` already has, with the fact package
widened and the output allowed to be a question, an explanation, an appreciation, or
nothing at all.

---

## 4. [§16 A] The product experience

The first interaction, for a mistake (§2.1), replacing the nine-item menu:

```
  Move 17.   Rh8+                              you spent 1m 31s

  You were winning here. You'd given up material for the attack
  and it was working.

  Then you played Rh8+. I'd like to know what you saw.

     [ Play me the line ]        <- board goes live from this position
     [ Just tell me ]            <- free text
     [ Show me the answer ]      <- skip, no question, full explanation
```

Three things are different and all three matter. He is told he was **winning** — the
truth, and the current card never says it. He is asked about **his plan**, not his error.
And **"Show me the answer" is always present**, so he is never made to answer a question
to get coaching. Your §9.

After he plays `Rh8+ Kg7` on the board:

```
  He does have Kg7 -- and Kf7. But nothing of yours covers
  h8, so he can simply take the rook, and he will.

  The move that wins is Bd3, and I doubt you'd have liked it:
  it looks like it just drops the bishop to Qxd3.

     [ Show me why Bd3 works ]      [ That's not what happened ]
```

`[ That's not what happened ]` is first-class. The constitution requires revisability,
and the student is the only one who can correct us.

The second interaction, weeks later, for the §2.2 good move — the one that cannot happen
today at all:

```
  Move 15.   Ba7                   a fine move, and a choice

  Your bishop was attacked and you put it where nothing can
  reach it. Bg4 -- the other bishop -- ignores the attack and
  hits his queen instead. He has to answer that first.

  Did you look at Bg4?

     [ No, I just saved the bishop ]
     [ I saw it but thought it loses a piece ]
     [ Show me Bg4 ]                    [ Not now ]
```

Contextual options, two of them, generated from this position's actual candidates — not a
nine-item psychological menu. Plus skip.

## 5. [§16 B–E] Existing capabilities, and the minimal changes

**Reusable as-is:** `line_board.py` (board demonstration, live), `coach/ask-move` (free
text + Stockfish comparison), `move_reasoning.py` (the differential test),
`contrastive_reasoner.py` (ranked question bank with claim-level silence),
`game_analyses.move_evaluations` (threat, opp_replies, PVs, Maia), `move_observations`
(time spent, destination safety), `coach_memory` (141 docs, 139 users),
`reflection_sessions` + `accepted_cause_service.py` (ask-and-persist with provenance),
`v5_llm_polish.py` (the facts-in-language-out pattern and its verifier).

### 5.1 The one new deterministic capability

**Two or three candidate moves with evals and a 4-ply PV, at the moments the coach
chooses to discuss.** Currently 98.0% of moves have none, which blocks §2.2 generally and
§2.3 entirely.

**Minimal form, and this is the part I want explicitly bounded:** computed **lazily for
the 2–4 moments per game the coach selects**, not as a corpus programme and not as a
re-derive. At roughly three positions per game that is a handful of engine calls on a
review that already runs Stockfish. **This is not a MultiPV expansion programme** and I
am not proposing to backfill 819,803 rows.

### 5.2 The other three changes

| change | why |
|---|---|
| **Let a moment declare `board`, `text`, `options` or `explain_only`** — the hardcoded `"input_mode": "options_only"` at `game_review_contracts.py:673` **and** the unconditional `prompt.options.map(...)` at `frontend/src/components/review/PersonalizedReviewCoach.jsx:470`. | ~~One literal is the questionnaire.~~ **Corrected 2026-12-08:** I said one backend literal was the questionnaire. It is not. A grep of `frontend/src` for `input_mode` returns **nothing** — the field is sent and ignored, and the options grid renders unconditionally. The literal is cosmetic; the frontend is the questionnaire. This is a two-file change, not a one-line one. |
| **A `should_discuss` gate** before any prompt — the interaction-level silence that does not exist (§1.5). Inputs: how interesting the moment is, whether we have asked already this game, whether we have discussed this theme recently. | Your §5. Without it, "don't ask because a detector fired" has no mechanism. |
| **Widen `coach_memory`** with what the student said, the position, the coach's tentative interpretation, the alternatives still open, any correction from the student, and what to explore next. | Your §11, and no new store — this is the eighth-store rule from the previous audit. |

Plus the carried-over `fen` on `puzzle_attempts`, without which practice cannot be
observed at all.

**Explicitly not in scope:** new behavioural classifiers; a new answer store; a corpus
re-derive; MultiPV backfill; a new page or route; fixing `is_brilliant` (the Maia filter
in §1.3a replaces it at zero cost, so the flag can simply stop being the trigger);
Play-with-Coach strength and colour (still the highest-value fix I have found —
195 sessions, 0 wins, 178 unfinished — and still a separate scope); the `time_taken_ms`
timer; the ceiling-pinned habit scores.

## 6. [§16 F] Conversation continuity

The §2.2 exchange, carried forward, is the whole point:

> **Session 1.** "Did you look at Bg4?" — *"No, I just saved the bishop."*
> **Remembered.** When a piece of his is attacked, he looks only at retreat squares.
> Tentative. Alternative open: he saw it and mis-calculated. Not a weakness — a style
> observation under review.
> **Session 2**, a position where he keeps the tension instead:
> "Last time, when your bishop was attacked you put it somewhere safe. Here you left it
> and played on. What was different?"

That final question is only askable because the first answer was stored *and read*. It is
also the shape of your §11 example, and it is three fields away.

## 7. [§16 G] Definition of done

Done is **not** that questions persist, and **not** that tests pass.

Done is: **the student is shown one of his own positions, asked something an experienced
coach would actually ask, answers it on the board or in his own words or declines without
penalty — and the next time ChessGuru speaks to him, it is different because of what he
said.**

Measured as an experience, in this order:

1. The §2.1 and §2.2 exchanges run end to end on those two real positions, with every
   chess claim board-verified. Checked by rendering, not by unit test.
2. A real student (not the product owner — §8) reaches the end of one exchange and the
   coach's next message quotes it back correctly.
3. He declines a question at least once and still gets useful coaching.
4. He contradicts the coach at least once and the stored interpretation changes.

**Immediate learning observations** — "you were winning here and the reply was forced" —
are available in the first session and are labelled as what was just seen.
**Established improvement** is a separate claim with a separate horizon, and the
`destination_safety_exact` miss rate (5.71% ±0.86pp over 4,432 eligible decisions) is a
reassessment metric that I will not report inside its own noise band.

## 8. Open questions

- **Which surface first?** I propose Game Review alone, because all three of my verified
  positions live there and `line_board.py` is already wired to it. Play With Coach, Coach
  Chat, Exercises and Training Plan stay untouched in V1 — your §12.
- **How many questions per game is right?** I would start at **one**, and only when the
  gate says the moment is worth it. A coach reviewing a game with a student discusses two
  or three moves, not fifteen.
- **Does the gate run at analysis time or review time?** Analysis time is cheaper and
  pre-computed; review time can account for what was discussed since. This decides where
  §5.1's lazy candidate computation sits.
- **Student S's 11 answers are developer testing**, as you said. They are used in this
  document only to verify that the machinery stores and renders correctly, never as
  behavioural evidence. The `chose_attack_over_safety` reading in the previous report
  should be treated as a hypothesis about a tester, not a finding about a student.

## 9. Pre-code requirements

1. Signoff on this document.
2. Agreement on the §4 mockups — the card is the product.
3. A decision on §5.1's bound: lazy per selected moment, confirmed as *not* a MultiPV
   programme.
4. Agreement that the `should_discuss` gate may choose silence often, including on
   moments a detector flagged.
5. The exposed `lichess_token` handled separately as a security item.
