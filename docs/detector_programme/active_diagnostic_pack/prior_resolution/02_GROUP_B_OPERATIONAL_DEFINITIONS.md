# Group B — 68 operational definitions

**Source:** `waived_rows_group_b_definitions.md`. Proposed per-ID handoff; read `00_SHARED_MEASUREMENT_CONTRACTS.md` first. Original canonical FIRE and MUST NOT FIRE wording is quoted as supplied. No code, engine or production test has been executed.

Every row defines the observable, the independent eligible denominator, explicit exclusions and a falsifier. These are proposed measurement contracts, not claims about a player. Direct knowledge and behavior proxies remain separate. No Lichess theme independently labels these constructs; any related tactical puzzles serve as item sources only.


## 06 · Risk-taking and playing personality


### CG-06-03 — Risk appetite

**Canonical FIRE:** Repeated preference for sound but practically volatile positions over comparable sound stable alternatives.

**Canonical MUST NOT FIRE:** Forced complications, blunders, or equating an engine evaluation swing with the player's willingness to risk.

**Scope:** player · **Needs:** RISK,Q,AG (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add RISK, AG.


**Observable / fires when:** When >=2 comparably sound alternatives have independently estimated different practical downside/volatility, record chosen higher-risk option and risk difference. Preference only if excess over matched peer/personal reference persists; report signed continuous preference.

**Denominator:** Independent discretionary risk-choice sets, weighted for available options; compare like rating/time/position.

**Stays silent on:** Forced complications, unsound blunders, volatility measured after actual move.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Uniform choices among same sound options; high error rate alone must not produce preference.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-06-04 — Risk aversion

**Canonical FIRE:** Repeated choice of sound lower-volatility options when comparable sound complications exist; weakness only if it incurs meaningful cost.

**Canonical MUST NOT FIRE:** Sound simplification when ahead, forced defense or absence of viable complex alternatives.

**Scope:** player · **Needs:** RISK,Q,AG (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add RISK, AG.


**Observable / fires when:** Mirror 06-03 for lower-risk choices. Report neutral preference separately from avoidable risk avoidance with independently established meaningful cost and alternative.

**Denominator:** Comparable sound differing-risk sets; separate costly-choice denominator of opportunities with superior viable risk-taking option.

**Stays silent on:** Sound simplification, forced defense, no viable alternatives.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Ahead actor simplifying soundly shows preference but never weakness.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-06-09 — Queen dependency

**Canonical FIRE:** Comparable queenless positions show a sustained skill deficit beyond normal phase, difficulty and material effects.

**Canonical MUST NOT FIRE:** Queen trades only in lost positions, sparse queenless games or conflating all endgames with queenless play.

**Scope:** player · **Needs:** H,DIFF,AG (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add H, DIFF, AG.


**Observable / fires when:** Compare meaningful avoidable error rate or expected-loss residual for queenless vs queen-present decisions matched by phase, material, position quality, clock and player rating. Fire sustained deficit only with overlap and uncertainty excluding practical null.

**Denominator:** Independent eligible decisions in both cohorts, grouped by game.

**Stays silent on:** Queens traded only in lost positions, phase confounding, sparse queenless sample.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Equalize quality within matched strata; raw queenless deficit must disappear.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-06-16 — Style adaptability

**Canonical FIRE:** Demonstrates sound changes of approach when position requirements change, across real opportunities to choose.

**Canonical MUST NOT FIRE:** Random variation in style, forced moves, or continuing a plan that remains appropriate.

**Scope:** player · **Needs:** PLAN,ACT,H,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add PLAN, ACT, H.


**Observable / fires when:** At verified change of positional requirements, identify appropriate alternative approaches and viable old approach; measure sound adaptation only when change in approach is genuinely beneficial.

**Denominator:** Independent change-point episodes with discretionary viable adjustment; separate retained-valid-plan events.

**Stays silent on:** Random style variation, forced moves, still-valid plan.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Changes without improvement must not count; correct continuation when plan still valid not failure.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


## 15 · Calculation


### CG-15-01 — One-move calculation

**Canonical FIRE:** Correctly identifies immediate legal consequences in a controlled task or an eligible simple game decision.

**Canonical MUST NOT FIRE:** Forced move as proof of calculation, immediate attack that is harmless or unsupported claim of mental process.

**Scope:** player · **Needs:** AS,TACT (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS.


**Observable / fires when:** In controlled task ask move plus immediate consequence or opponent response; grade legal predicted consequence against exact board and verified relevant result. Game evidence supports execution only.

**Denominator:** Unassisted first attempts on distinct nonforced one-move consequence tasks.

**Stays silent on:** Forced move, harmless attacks, guessed cognition.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Correct move with incorrect predicted consequence must not receive full calculation credit.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-15-02 — Two-move calculation

**Canonical FIRE:** Correctly resolves a short sequence requiring the player's next decision beyond opponent reply in an assessment or relevant tactic.

**Canonical MUST NOT FIRE:** Only immediate consequence, forced cleanup or opponent cooperation required.

**Scope:** player · **Needs:** AS,TACT (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS.


**Observable / fires when:** Ask player to submit own move, relevant reply and next own decision; grade against legal proof tree and accepted alternatives with consequence requiring second own move.

**Denominator:** Independent verified two-move tasks with at least one meaningful follow-up choice.

**Stays silent on:** Forced cleanup, one-move payoff, cooperative reply.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Player solves first move but loses continuation; full credit withheld.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-15-03 — Deep calculation

**Canonical FIRE:** Successfully solves a verified longer branching sequence whose decisive consequence requires that depth.

**Canonical MUST NOT FIRE:** Lengthy forced recaptures, engine PV length alone, or correct move that may have been guessed.

**Scope:** player · **Needs:** AS,TACT,DIFF (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS, DIFF.


**Observable / fires when:** Use verified deeper proof tree (start at >=3 consequential own decisions or equivalent branching depth, calibrated); require explicit submitted branches or continuation plus endpoint result, not initial move alone.

**Denominator:** Independent depth-binned tasks with verified branching and consequential horizon.

**Stays silent on:** Forced recaptures, PV length, lucky first move.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Append forced cleanup to shallow task; depth bin invariant. Wrong defense branch loses credit.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-15-04 — Calculation accuracy

**Canonical FIRE:** In an explicit line submission, stated legal sequence and consequences withstand relevant opposition.

**Canonical MUST NOT FIRE:** Inferring exact calculated variation from played move or penalizing equally valid alternatives.

**Scope:** player · **Needs:** AS,TACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS.


**Observable / fires when:** Grade explicitly submitted legal line and stated consequence against verified relevant opposition; count missing required branches separately from illegal moves and evaluation errors. Accept alternative sound lines.

**Denominator:** Completed independent line submissions with independently specified required responses; report per-line and per-decision accuracy.

**Stays silent on:** PGN-inferred thought, equivalent alternate rejected.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Correct first move but illegal subsequent move must fail line grade; equivalent sound alternative passes.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-15-05 — Calculation consistency

**Canonical FIRE:** Across independent choices in a combination or submitted line, maintains correct tactical reasoning and outcomes.

**Canonical MUST NOT FIRE:** Counting forced moves as evidence or treating opponent deviation as player's calculation error.

**Scope:** player · **Needs:** AS,H,TACT (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS, H.


**Observable / fires when:** In verified combination track each discretionary continuation and remaining proof; compute consistency of correct decisions across independent combinations, separate explicit reasoning from game execution proxy.

**Denominator:** Independent decision nodes in eligible sequences, clustered by combination; also whole-combination completion rate.

**Stays silent on:** Forced moves, opponent deviation invalidating original line.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Add forced moves: consistency unchanged. New defense must trigger reproof rather than penalty.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-15-06 — Opponent best-response awareness

**Canonical FIRE:** Identifies relevant strong reply in assessment, or chooses a move robust to that reply in game.

**Canonical MUST NOT FIRE:** A correct move alone proves internal awareness; refutation outside declared difficulty or alternative sound reply.

**Scope:** player · **Needs:** AS,TACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS.


**Observable / fires when:** Before feedback ask for opponent strongest relevant reply or one of verified equivalence set; grade submitted reply and consequences. Robust game choice separately recorded as robust execution.

**Denominator:** Independent tasks with meaningful distinct reply choices; game robust-choice denominator separate.

**Stays silent on:** Correct own move alone proves awareness; unverified reply.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Correct own move plus misses strongest reply => robust move credit only, not awareness.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-15-07 — Defensive resource oversight

**Canonical FIRE:** Chosen line fails to a specific available meaningful defensive resource that a viable alternative avoids.

**Canonical MUST NOT FIRE:** Imaginary defense, already unavoidable failure, or opponent chooses an inferior response without changing original soundness.

**Scope:** player · **Needs:** AS,TACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS.


**Observable / fires when:** Identify chosen line refuted by specific legal defensive resource and alternative avoiding refutation; record missed resource explicitly when line is submitted, otherwise label move objectively vulnerable.

**Denominator:** Independent choices/line tasks where material defensive resource exists and is avoidable.

**Stays silent on:** Imaginary defense, unavoidable failure, irrelevant opponent choice.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Replace defense with illegal or ineffective response; oversight label must disappear.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-15-08 — Candidate move omission

**Canonical FIRE:** In explicit candidate-generation exercise, omits a materially relevant viable candidate despite task asking for it.

**Canonical MUST NOT FIRE:** Inferring candidates not considered from PGN, or omitting an equivalent redundant option.

**Scope:** player · **Needs:** AS,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS.


**Observable / fires when:** Ask player to generate candidates before suggestions; independent reviewers group materially relevant viable moves by mechanism/equivalence; count essential candidate classes omitted, grade only within task time/instructions.

**Denominator:** Required candidate classes across independently authored generation tasks; not all legal moves.

**Stays silent on:** PGN inference, redundant equivalent move omitted.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Submit different move in same equivalence class; no omission. Omit distinct only-saving class => miss.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-15-09 — Forcing-line calculation

**Canonical FIRE:** Accurately handles consequential checks, captures and threats through relevant defenses in test or game proxy.

**Canonical MUST NOT FIRE:** Blindly selecting forcing moves, long but forced sequence or refuted tactic.

**Scope:** player · **Needs:** AS,TACT (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS.


**Observable / fires when:** Use proof trees containing consequential checks/captures/threats; grade independently supplied forcing choices and relevant defenses, including nonforcing alternatives if equivalently valid.

**Denominator:** Independent forcing-line tasks or discretionary nodes; separate game proxy.

**Stays silent on:** Checks for their own sake, forced cleanup, refuted line.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Actor always checks but loses payoff; no credit for forcing-line accuracy.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-15-10 — Non-forcing-line calculation

**Canonical FIRE:** Recognizes a necessary quiet continuation and its concrete consequences in a relevant calculation task.

**Canonical MUST NOT FIRE:** A routine quiet move, an equivalent forcing line, or a move supported only by static preference.

**Scope:** player · **Needs:** AS,TACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS.


**Observable / fires when:** Use task where verified decisive continuation includes necessary quiet move (no equivalent forcing route); require its selection and correct concrete consequence after defense.

**Denominator:** Independent quiet-key tasks with accepted alternatives.

**Stays silent on:** Routine quiet move, equivalent forcing line, static preference.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Add equivalent forcing win; no required-quiet miss for choosing it.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-15-11 — Variation branching

**Canonical FIRE:** Correctly accounts for multiple independently meaningful opponent replies in explicit analysis task.

**Canonical MUST NOT FIRE:** Only one forced line, listing irrelevant legal moves or inferring branches from chosen game move.

**Scope:** player · **Needs:** AS,TACT (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS.


**Observable / fires when:** Ask for continuations against >=2 distinct relevant opponent replies; independently grade each branch, requiring meaningful coverage of defenses instead of exhaustive legal enumeration.

**Denominator:** Relevant branch classes in independent explicit tasks; report complete-task rate too.

**Stays silent on:** One forced line, irrelevant moves, assumed branches from PGN.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Actor solves first branch but fails second; partial not full branching credit.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-15-12 — Visualization

**Canonical FIRE:** Accurately reconstructs piece locations or legal consequences after a hidden-board or line-following task.

**Canonical MUST NOT FIRE:** PGN accuracy alone, UI showing final board or task error unrelated to visualization.

**Scope:** player · **Needs:** AS (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS.


**Observable / fires when:** Show initial board, present sequence without showing final board, ask piece/square or legal consequence; verify exact board after legal replay. Capture task visibility and accessibility.

**Denominator:** Independent hidden-board questions stratified by sequence length and piece count.

**Stays silent on:** Final board visible, UI error, PGN accuracy.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Reveal final board => task ineligible for visualization; known exact replay grades answers.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-15-13 — Calculation horizon

**Canonical FIRE:** Submitted calculation stops before a consequential reply changes its stated outcome, or game proxy shows repeat missed deep refutations at tested depth.

**Canonical MUST NOT FIRE:** A long engine line with no decisive change, unobserved thought, or adequate evaluation before line end.

**Scope:** player · **Needs:** AS,TACT,DIFF (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS, DIFF.


**Observable / fires when:** On submitted line with asserted result, detect decisive legal reply beyond submitted horizon that reverses result; verify no adequate endpoint evaluation. Game proxy = repeated misses of verified deep refutations in matched opportunities, not mental stopping.

**Denominator:** Independent submitted lines with testable endpoint; separate game proxy denominator of depth-matched refutation opportunities.

**Stays silent on:** Long PV without changed result, unobserved thoughts, adequate stop.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Add harmless forced cleanup only; horizon error must not rise.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-15-14 — Wishful-thinking pattern

**Canonical FIRE:** Repeated choices work only if opponent makes an identifiable inferior reply, while robust alternatives exist.

**Canonical MUST NOT FIRE:** Practical risk in lost position, sound trap with viable fallback, or claims about intended reply without assessment.

**Scope:** player · **Needs:** TACT,Q,AG,AS (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AG, AS.


**Observable / fires when:** Find discretionary choices unsound against verified reply but successful against a plausible inferior one, with robust viable alternative. Aggregate repeat rate as cooperation-dependent choices; actual expected opponent reply requires explicit assessment.

**Denominator:** Independent decisions with both a robust and cooperation-dependent option; stratify difficulty and position state.

**Stays silent on:** Lost-position practical risk, sound traps, no evidence of expected reply.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Sound trap with equal fallback and same tempting reply must stay negative.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-15-15 — Move-order calculation

**Canonical FIRE:** Finds correct ordering of otherwise plausible moves where changing order yields materially different consequences.

**Canonical MUST NOT FIRE:** Transpositions with equivalent outcome, forced order with no independent choice or cosmetic sequence change.

**Scope:** player · **Needs:** AS,TACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS.


**Observable / fires when:** Construct task containing same plausible move ideas in different legal orders; verify order materially changes result due to opponent resource; grade chosen order and mechanism, accept transpositions.

**Denominator:** Independent order-sensitive tasks with discretionary choice.

**Stays silent on:** Forced order, equivalent transposition, cosmetic difference.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Both orders yield same verified result => remove from denominator.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-15-16 — Intermediate-move awareness

**Canonical FIRE:** Recognizes a consequential unexpected move within a forcing sequence that changes expected outcome.

**Canonical MUST NOT FIRE:** Ordinary recapture, any intermediate check with no effect or equivalent line.

**Scope:** player · **Needs:** AS,TACT (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS.


**Observable / fires when:** Use actual forcing sequence with a consequential intermediate move changing expected result; grade identification/response under legal alternatives. Game proxy only observed selection.

**Denominator:** Independent opportunities for meaningful intermediate move; collapse shared combo.

**Stays silent on:** Routine recapture, harmless check, equivalent line.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Same check without effect on outcome must not count as required intermediate move.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-15-17 — Final-position evaluation

**Canonical FIRE:** In explicit calculation task, correctly evaluates the position reached at the end, including relevant threats and compensation.

**Canonical MUST NOT FIRE:** Correct line but no evaluation response, engine numerical match demanded unnecessarily or unresolved position.

**Scope:** player · **Needs:** AS,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS.


**Observable / fires when:** After line submission ask resulting position category and main relevant factor (mate, material, compensation, threat); compare reviewed acceptable outcomes with uncertainty and exact proof where possible.

**Denominator:** Completed unassisted endpoint evaluation prompts with determinate reference.

**Stays silent on:** Correct line without response, exact cp demanded, unresolved reference.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Correct sequence plus wrong outcome grade calculation separately from evaluation.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


## 16 · Judgment


### CG-16-01 — Best-move selection

**Canonical FIRE:** Chooses a move within declared equivalence of strongest verified options at an eligible decision.

**Canonical MUST NOT FIRE:** Single exact engine top move required despite equivalent alternatives, forced move as skill evidence or unstable analysis.

**Scope:** move+player · **Needs:** Q (implicit BOARD for chess decisions).

**Feasibility:** Move-level procedure — verify proof/candidate providers.


**Observable / fires when:** At discretionary position verify candidate values and strongest equivalence set; grade actual move as best-class if difference within declared numerical uncertainty/tolerance, not top rank alone.

**Denominator:** Independent decisions with >=2 legal moves and stable verified classification.

**Stays silent on:** Forced move, unstable rank, equivalent alternative excluded.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Swap engine order of equivalent moves; result invariant.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-16-02 — Good-move selection

**Canonical FIRE:** Chooses any sound continuation preserving practical and objective prospects within meaningful tolerance.

**Canonical MUST NOT FIRE:** Only engine rank, cosmetic centipawn gap or opponent's later error rescuing an unsound choice.

**Scope:** move+player · **Needs:** Q,RISK (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add RISK.


**Observable / fires when:** Grade actual choice as sound if it preserves relevant board outcome and objective prospects within declared materiality band; practical assessment separate unless calibrated.

**Denominator:** Independent assessable discretionary decisions, coverage reported.

**Stays silent on:** Cosmetic cp gap, rescued by later opponent mistake.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Same sound value but lower engine rank must receive credit; genuine outcome downgrade must not.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-16-03 — Only-move recognition

**Canonical FIRE:** Finds a unique move preserving relevant outcome when other legal meaningful choices materially worsen it.

**Canonical MUST NOT FIRE:** Only legal move, several equivalent moves, or tiny evaluation differences falsely implying uniqueness.

**Scope:** move+player · **Needs:** Q,MATE,TB (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add TB.


**Observable / fires when:** Enumerate all legal alternatives and establish exactly one preserves relevant outcome or material prospects; actual choice gets found/missed. If not all alternatives settled, uniqueness unknown.

**Denominator:** Independent unique-saving/winning choice opportunities with >=2 legal moves.

**Stays silent on:** Only legal move, two equivalent answers, tiny gaps.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Add second sound alternative; must no longer classify only-move.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-16-04 — Critical-decision recognition

**Canonical FIRE:** In assessment identifies a genuine high-impact decision, or game behavior allocates appropriate care and finds sound answer at such moment.

**Canonical MUST NOT FIRE:** Engine evaluation alone, forced moves, or claiming recognition solely from outcome.

**Scope:** player · **Needs:** Q,DIFF,CLOCK,AS (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add DIFF, CLOCK, AS.


**Observable / fires when:** Define ex ante criticality by consequence spread among plausible candidates, separate difficulty. Ask identify high-impact moment or record appropriate effort plus sound choice conditional on clock and familiarity; distinguish direct recognition vs behavior proxy.

**Denominator:** Verified consequential discretionary decisions; matched ordinary controls, direct tasks separately.

**Stays silent on:** cp_loss-defined criticality, forced moves, success alone.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Keep B fixed and change actual move; criticality unchanged. Fast obvious saving move not automatically poor care.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-16-05 — Practical decision-making

**Canonical FIRE:** Selects sound continuation with manageable concrete demands for player/context when viable alternatives exist.

**Canonical MUST NOT FIRE:** Simpler always better, inferior play justified merely as practical, or unvalidated human difficulty claim.

**Scope:** player · **Needs:** Q,DIFF,RISK (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add DIFF, RISK.


**Observable / fires when:** Within sound alternatives measure prospective human expected loss across relevant future decisions (fixed rating/reference clock); credit lower practical burden without objective concession when appropriate. Report practical choice, not motive.

**Denominator:** Independent decisions with meaningful differences in validated human demands among sound candidates.

**Stays silent on:** Simpler always better, inferior move excused, uncalibrated difficulty.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Where complex option has lower human error risk, simplistic rule must not prefer quiet automatically.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-16-06 — Unnecessary complexity

**Canonical FIRE:** Chooses avoidably harder volatile line with no meaningful objective or practical gain and a reliable alternative exists.

**Canonical MUST NOT FIRE:** Necessary complication, sound equal style preference without cost, or longer engine PV alone.

**Scope:** player · **Needs:** Q,DIFF,RISK (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add DIFF, RISK.


**Observable / fires when:** Detect actual choice of higher validated practical burden with material expected downside and no compensating objective/practical gain when reliable sound alternative exists.

**Denominator:** Discretionary comparable alternatives with proven difference in practical burden.

**Stays silent on:** Necessary complexity, neutral preference without cost, PV length.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Equally sound sharp preference without measured cost not a fault.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-16-07 — Unnecessary passivity

**Canonical FIRE:** Concedes meaningful activity or pressure despite sound active alternative and no compensating benefit.

**Canonical MUST NOT FIRE:** Necessary defense, sound prophylaxis, equivalent quiet play or superficial lack of aggression.

**Scope:** move+player · **Needs:** ACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add ACT.


**Observable / fires when:** Define meaningful lost activity via useful role graph, active sound alternative, and actual inferior passive choice with no compensating benefit; return concrete lost role.

**Denominator:** Eligible decisions with sound active and passive alternatives including harmful passive choices.

**Stays silent on:** Prophylaxis, forced defense, sound quiet play.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Quiet defensive move enabling counterplay must not be penalized for lack of threats.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-16-08 — Position evaluation

**Canonical FIRE:** In explicit assessment, correctly identifies relative prospects and relevant reasons under actual position.

**Canonical MUST NOT FIRE:** Inferring evaluation from one game move, demanding exact centipawns, or unclear reference judgment.

**Scope:** player · **Needs:** AS,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS.


**Observable / fires when:** Ask position verdict (better/equal/worse or winning/drawn/lost where exact) and relevant reason; grade against independently reviewed acceptable bands/reasons, separating result and reason.

**Denominator:** Independent explicit position evaluation items with stable reference.

**Stays silent on:** PGN guess, exact cp requirement, unclear reference.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Two defensible evaluations on borderline position accepted or item excluded; no single engine-rank forcing.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-16-09 — Material evaluation

**Canonical FIRE:** Correctly judges material balance and its relevance to the actual position in assessment or consequential exchange.

**Canonical MUST NOT FIRE:** Raw point count overriding mate, promotion or compensation; forced trade as proof.

**Scope:** player · **Needs:** AS,ACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS, ACT.


**Observable / fires when:** Ask material inventory and actual consequence of imbalance or trade; grade both count and contextual judgment (mate/promotion/compensation) against reviewed alternatives; game proxy exchange judgment separate.

**Denominator:** Independent assessment positions with material relevance; verified discretionary exchange opportunities separately.

**Stays silent on:** Raw count overriding mate, forced trade.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Material-up but forced mated actor selecting winning verdict fails contextual grade despite correct count.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-16-10 — Compensation evaluation

**Canonical FIRE:** Correctly identifies whether activity, structure, initiative or tactics justify material investment in a tested decision.

**Canonical MUST NOT FIRE:** Material deficit alone, speculative compensation without support or outcome based on opponent mistake.

**Scope:** player · **Needs:** AS,ACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS, ACT.


**Observable / fires when:** For material investment task ask whether compensation is adequate and identify mechanism; judge using proof/independent reviewer, label game move as demonstrated sound sacrifice only, not private evaluation.

**Denominator:** Independent compensation assessments or consequential choices with known alternatives, reported separately.

**Stays silent on:** Speculative unsupported claim, material deficit alone, opponent gifts.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Same deficit with no credible compensation must not receive positive credit.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-16-11 — Imbalance evaluation

**Canonical FIRE:** Correctly assesses competing material, activity, space or king-safety factors and their practical relevance.

**Canonical MUST NOT FIRE:** Listing imbalances without judgment, generic material count or a single move proving awareness.

**Scope:** player · **Needs:** AS,ACT,STRUCT,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS, ACT.


**Observable / fires when:** Ask relative prospects and select or generate key competing factors; require correct tradeoff, not list of features; verify accepted explanations independently.

**Denominator:** Independent imbalance tasks with at least two relevant competing factors.

**Stays silent on:** Listing facts without weighing, raw material, single PGN move.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Correct factor list but wrong comparative judgment yields partial not full credit.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-16-12 — Exchange judgment

**Canonical FIRE:** Chooses/avoids exchange based on meaningful resulting material, structure, activity or ending outcome.

**Canonical MUST NOT FIRE:** Nominal equal-value trade alone, forced recapture or equivalent options.

**Scope:** move+player · **Needs:** Q,STRUCT,ACT,TB (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add ACT, TB.


**Observable / fires when:** Compare voluntary exchange and refusal candidates to stable endpoint; identify outcome/role/structure difference that matters and grade actual choice. Direct understanding only via assessment.

**Denominator:** Independent meaningful trade-choice sets with sound alternatives.

**Stays silent on:** Forced recapture, nominal equality, equivalent options.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Equal material trade causing provable loss vs keep alternative must be failure; sound equal trade no penalty.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-16-13 — Long-term judgment

**Canonical FIRE:** Selects a sound decision whose lasting strategic consequences are demonstrably favorable compared with alternatives.

**Canonical MUST NOT FIRE:** Unverifiable future intentions, short-term engine preference or tactical payoff alone.

**Scope:** player · **Needs:** PLAN,ACT,STRUCT,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add PLAN, ACT.


**Observable / fires when:** Identify independently reviewed durable strategic benefit (stable weak square, role, favorable ending) after candidate, persisting through credible responses; compare alternatives; distinguish tactical wins from long-term judgment.

**Denominator:** Discretionary choices with demonstrably different lasting consequences; validated tasks when game evidence uncertain.

**Stays silent on:** Future intent, shallow eval preference, tactical payoff only.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Short-lived gain disappears under best defense; no long-term benefit credit.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-16-14 — Short-term temptation

**Canonical FIRE:** Takes immediate apparent benefit at identifiable larger future cost when a sound alternative exists.

**Canonical MUST NOT FIRE:** Sound tactical gain, necessary practical risk or unrelated later mistake.

**Scope:** move+player · **Needs:** Q,TACT,PLAN (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add PLAN.


**Observable / fires when:** Identify actual immediate benefit (material/tempo/threat) and larger verified downstream cost linked to same decision, with superior viable alternative. Record observed short-term tradeoff, not intention.

**Denominator:** Independent choice sets with tempting immediate benefit and credible longer-term downside.

**Stays silent on:** Sound tactical gain, necessary risk, unrelated later mistake.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Same immediate capture followed by unrelated blunder must not be temptation failure.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-16-15 — Risk-reward judgment

**Canonical FIRE:** Chooses risk proportional to real position needs and available sound alternatives, or needlessly takes/avoids costly risk.

**Canonical MUST NOT FIRE:** Treating all sacrifices as risky, forcing complications in lost position as errors or equating variance with bad judgment.

**Scope:** player · **Needs:** RISK,Q,DIFF (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add RISK, DIFF.


**Observable / fires when:** Compare alternative objective outcomes and calibrated practical upside/downside relative to current state. Credit appropriate risk; flag only demonstrated avoidable cost of excess or insufficient risk, not neutral variance.

**Denominator:** Independent decisions with materially different risk tradeoffs and viable alternatives, stratified by winning/losing state.

**Stays silent on:** All sacrifices risky, necessary complications, variance alone.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Losing actor with only credible counterplay must not be flagged excessive risk.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-16-16 — Threat prioritization

**Canonical FIRE:** When multiple threats matter, resolves the most consequential or finds a move addressing both without worse concession.

**Canonical MUST NOT FIRE:** Harmless threat, no viable answer or sound counterattack that overrides urgency.

**Scope:** move+player · **Needs:** TH,Q (implicit BOARD for chess decisions).

**Feasibility:** Move-level procedure — verify proof/candidate providers.


**Observable / fires when:** Enumerate independent consequential threats, rank by verified loss and urgency; grade move that resolves all or optimally prioritizes with viable alternative, accounting for superior counterplay.

**Denominator:** Independent multiple-threat choice sets with viable resolution.

**Stays silent on:** Duplicate threat, harmless attack, unavoidable loss.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Move counter-mates before losing queen; correct priority, not threat neglect.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-16-17 — Defensive urgency

**Canonical FIRE:** Distinguishes immediate actionable danger from slower concerns in a tested decision; acts in time when possible.

**Canonical MUST NOT FIRE:** Every check urgent beyond legal response, generic prophylaxis or unavoidable danger.

**Scope:** move+player · **Needs:** TH,Q,AS (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS.


**Observable / fires when:** Separate imminent proof (next-turn or short forced loss) from slower viable plans; grade adequate response when immediate cost avoidable. In tasks ask urgency explicitly; in games observe response only.

**Denominator:** Independent urgent-threat decisions with meaningful choice; include slower-control tasks.

**Stays silent on:** Every check deemed severe, generic prophylaxis, inevitable loss.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Harmless check with several safe responses not high-urgency diagnostic event.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-16-18 — Winning-position judgment

**Canonical FIRE:** Chooses reliable sound conversion in a demonstrated winning position, or avoidably jeopardizes win.

**Canonical MUST NOT FIRE:** Equivalent winning line, unclear advantage or mere slow conversion.

**Scope:** move+player · **Needs:** Q,TB,RISK (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add TB, RISK.


**Observable / fires when:** From verified won or stable winning band, compare choice's outcome preservation and practical reliability; credit reliable sound routes, flag avoidable meaningful jeopardy; separate exact from estimated.

**Denominator:** Independent discretionary winning-state decisions, matched difficulty.

**Stays silent on:** Equivalent win, unclear edge, merely slow conversion.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Long but exact winning line preserves credit; drawn alternative from win fails.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-16-19 — Losing-position judgment

**Canonical FIRE:** In genuinely inferior position, chooses soundest available resistance or creates credible practical chances.

**Canonical MUST NOT FIRE:** Forced loss with no choices, speculative bad move worsening defensible position or opponent gifts alone.

**Scope:** move+player · **Needs:** Q,TB,RISK (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add TB, RISK.


**Observable / fires when:** In genuine inferior state with discretionary resistance compare best attainable objective result and calibrated practical recovery chances; credit credible sound resistance, avoid equating opponent gift with own skill.

**Denominator:** Independent inferior-state decisions with viable variation in resistance.

**Stays silent on:** Forced loss no choice, reckless loss of draw, gift alone.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Only route to exact draw must score above unsound speculative attack.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-16-20 — Equal-position judgment

**Canonical FIRE:** Maintains balanced prospects or sound practical chances when a meaningful choice exists.

**Canonical MUST NOT FIRE:** Tiny fluctuations, accepting sound imbalance or position not demonstrably balanced.

**Scope:** move+player · **Needs:** Q,RISK (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add RISK.


**Observable / fires when:** In independently established balanced band, grade discretionary sound options retaining prospects; allow sound imbalances, flag only meaningful avoidable deterioration.

**Denominator:** Independent balanced discretionary positions with stable evaluations.

**Stays silent on:** Tiny fluctuations, sound imbalance, uncertain state.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Two very different but equal moves must both pass.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


## 17 · Planning and adaptability


### CG-17-01 — Strategic plan formation

**Canonical FIRE:** In explicit assessment identifies a coherent viable objective and means to pursue it in the given structure.

**Canonical MUST NOT FIRE:** Generic advice, vague intent, or assuming a plan from single move.

**Scope:** player · **Needs:** AS,PLAN (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS, PLAN.


**Observable / fires when:** In explicit task ask objective plus implementing means, e.g. tap target/role then play first step; grade against independent viable objective-action graph incl alternative plans; prompted selection and free generation separate.

**Denominator:** Independent representative strategic plan tasks.

**Stays silent on:** Generic advice, vague intent, one game move.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Select correct objective but incompatible move => partial, no coherent-plan credit.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-17-02 — Plan consistency

**Canonical FIRE:** A sequence of independent sound moves advances the same identifiable useful objective while it remains viable.

**Canonical MUST NOT FIRE:** Forced sequence, repetition without progress or rigidly pursuing outdated objective.

**Scope:** player · **Needs:** PLAN,H,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add PLAN, H.


**Observable / fires when:** Track objective ID and subgoal path across independent player moves; require verified progress or maintenance at >=2 meaningful choices (initial design), objective remains viable. Count transitions that advance viable graph; ambiguous objectives unknown.

**Denominator:** Independent objective episodes with >=2 discretionary decisions and stable viability.

**Stays silent on:** Forced sequence, aimless repetition, outdated objective.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Same target with no measurable progress must not automatically pass.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-17-03 — Plan execution

**Canonical FIRE:** A coherent plan reaches its meaningful strategic objective through sound choices, or fails through a preventable omission.

**Canonical MUST NOT FIRE:** Opponent gift alone, tactical change invalidating plan or unattested private intention.

**Scope:** player · **Needs:** PLAN,H,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add PLAN, H.


**Observable / fires when:** Establish explicit or observable objective with completion predicate, follow until achieved, invalidated or abandoned; credit achievement with player-contributed progress, failure only when viable missing step causally prevents completion.

**Denominator:** Independent viable plan episodes with observable terminal status; censor incomplete/invalidated episodes.

**Stays silent on:** Gift alone, tactical change, inferred private intention.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Opponent gives target for free without contributing plan moves; no execution credit.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-17-04 — Plan adjustment

**Canonical FIRE:** Changes approach soundly in response to a relevant new threat, structure or opportunity.

**Canonical MUST NOT FIRE:** Random change, unnecessary abandonment or forced move with no choice.

**Scope:** player · **Needs:** PLAN,TH,H,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add PLAN, H.


**Observable / fires when:** At verified change point compare old graph viability and newly viable objective; credit discretionary sound switch when improves response; record change trigger.

**Denominator:** Independent changed-circumstance episodes with viable adjustment.

**Stays silent on:** Random switching, needless abandonment, forced move.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Old plan remains sound after superficial change => no required adjustment.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-17-05 — Plan rigidity

**Canonical FIRE:** Continues a previously viable but now inferior objective after observable circumstances change, despite sound adjustment.

**Canonical MUST NOT FIRE:** Continuing a valid plan, forced continuation or unsupported attribution of intention.

**Scope:** player · **Needs:** PLAN,H,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add PLAN, H.


**Observable / fires when:** Identify formerly viable objective now objectively inferior after change; detect continued action serving old graph with avoidable meaningful cost despite viable adjustment.

**Denominator:** Independent changed circumstances with old objective invalid and sound alternative; count episodes not repeated moves.

**Stays silent on:** Valid continuation, forced choice, unsupported mental intent.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Same repeated target but still viable must stay negative.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-17-06 — Weakness identification

**Canonical FIRE:** Identifies an actual exploitable structural, square or piece weakness in a task or chooses a move targeting it effectively.

**Canonical MUST NOT FIRE:** Any isolated pawn or undefended square regardless of exploitability; PGN cannot prove explicit recognition.

**Scope:** move+player · **Needs:** AS,ACT,STRUCT,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS, ACT.


**Observable / fires when:** Define weakness as target with credible sound access/exploitation; in task ask identify target plus mechanism, in game record effective targeting only. Independently verify target not just static trait.

**Denominator:** Independent tasks/decisions with actionable weakness and viable choices, separate direct and proxy.

**Stays silent on:** Any isolated pawn, defended inaccessible square, PGN mind-reading.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Isolated pawn impossible to exploit must not be reference weakness.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-17-07 — Weakness targeting

**Canonical FIRE:** Directs relevant resources toward an existing exploitable weakness and creates meaningful pressure.

**Canonical MUST NOT FIRE:** Attacking well-defended harmless target, irrelevant maneuver or more urgent threat ignored.

**Scope:** move+player · **Needs:** PLAN,ACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add PLAN, ACT.


**Observable / fires when:** Given verified exploitable target, identify action adding meaningful threat/access or improving attack-defense relation soundly; track sustained progress toward target.

**Denominator:** Independent decisions where genuine targeting resource exists.

**Stays silent on:** Harmless defended target, irrelevant maneuver, urgent danger ignored.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Adding redundant attacker with no change in pressure must not earn credit.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-17-08 — Two-weakness principle

**Canonical FIRE:** Creates or exploits a second distinct target that stretches defense when first target alone is insufficient.

**Canonical MUST NOT FIRE:** Two weaknesses merely present, second target irrelevant, or first already yields forced win.

**Scope:** player · **Needs:** PLAN,ACT,H,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add PLAN, ACT, H.


**Observable / fires when:** Prove first target alone held, second independent weakness available; show sound pressure on second forces defender tradeoff or frees first target, with meaningful gain. Link resources to both objectives.

**Denominator:** Independent episodes where initial pressure insufficient and second target can stretch defense.

**Stays silent on:** Two static weaknesses, irrelevant second, first already wins.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** If same defender can cover both at no cost, no two-weakness mechanism.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-17-09 — Improving-move recognition

**Canonical FIRE:** Finds a sound quiet improvement in activity, structure or prophylaxis when no urgent tactic dictates play.

**Canonical MUST NOT FIRE:** Any quiet move, equivalent forcing solution or insignificant engine preference.

**Scope:** move+player · **Needs:** ACT,PLAN,TH,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add ACT, PLAN.


**Observable / fires when:** In nonurgent position identify quiet sound meaningful activity/structure/prophylaxis improvement, accept all valid approaches; miss only if actual move loses meaningful opportunity, not equivalent forcing choice.

**Denominator:** Independent nonurgent discretionary positions with reviewed improvement options.

**Stays silent on:** Any quiet move, equivalent forcing solution, noise.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Quiet waiting move with no useful effect must not earn improvement credit.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-17-11 — Attack-to-defense switching

**Canonical FIRE:** When real opponent danger supersedes attack, changes priorities soundly to prevent loss.

**Canonical MUST NOT FIRE:** Abandoning sound attack that resolves danger, forced reply only or harmless threats.

**Scope:** player · **Needs:** PLAN,TH,H,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add PLAN, H.


**Observable / fires when:** At transition from viable own attack to urgent real enemy danger, find defensive or counterattacking alternatives that avert loss; credit discretionary change in priority if needed, record forced cases separately.

**Denominator:** Independent attack episodes with changed urgent threat and sound choice.

**Stays silent on:** Sound attack that answers danger, forced response, harmless threat.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Counterattack that mates first is valid priority, not refusal to defend.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-17-12 — Defense-to-attack switching

**Canonical FIRE:** After pressure eases or a credible counterattack becomes available, adopts sound active play when it improves chances.

**Canonical MUST NOT FIRE:** Unsound premature counterattack, necessary continued defense or mere check.

**Scope:** player · **Needs:** PLAN,TH,ACT,H,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add PLAN, ACT, H.


**Observable / fires when:** After verified danger reduced or credible active resource appears, compare sound continued defense with beneficial active option; credit discretionary active switch when improves prospects.

**Denominator:** Independent defensive episodes with viable beneficial counterplay.

**Stays silent on:** Premature attack, necessary defense, mere check.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Pressure not yet removed and active move loses => no adaptation credit.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-17-13 — Structural adaptability

**Canonical FIRE:** Changes piece placement or plan appropriately after a material pawn-structure change.

**Canonical MUST NOT FIRE:** Any pawn move, unchanged strategic needs or forced response.

**Scope:** player · **Needs:** STRUCT,PLAN,H,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add PLAN, H.


**Observable / fires when:** Identify consequential pawn structure change via before/after class and role graph; require change in viable piece jobs/objectives; grade sound repositioning or revised plan over next discretionary window.

**Denominator:** Independent structure-change episodes requiring adaptation; predeclare window (start 3 independent moves).

**Stays silent on:** Any pawn move, unchanged needs, forced response.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Pawn exchange leaving strategic requirements unchanged not an adjustment opportunity.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-17-14 — Material adaptability

**Canonical FIRE:** Adapts play to changed material composition, including new piece roles or endgame plans when consequential.

**Canonical MUST NOT FIRE:** Routine recapture, irrelevant exchange or strategy unchanged for good reason.

**Scope:** player · **Needs:** PLAN,ACT,H,Q,TB (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add PLAN, ACT, H, TB.


**Observable / fires when:** On consequential material composition transition, identify changed role/endgame demands; grade discretionary moves serving appropriate new objective, accept continued strategy if still viable.

**Denominator:** Independent material-change episodes with reviewed changed demands.

**Stays silent on:** Routine recapture, irrelevant exchange, unchanged appropriate strategy.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Exchange does not change useful plan => no adaptation requirement.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-17-15 — Unfamiliar-position adaptability

**Canonical FIRE:** Maintains sound independent decision quality in demonstrably unfamiliar positions relative to comparable familiar ones.

**Canonical MUST NOT FIRE:** Unknown repertoire labeled unfamiliar, forced moves or differences in position difficulty.

**Scope:** player · **Needs:** OPEN,H,DIFF,AG (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add OPEN, H, DIFF, AG.


**Observable / fires when:** Define unfamiliar by prior tracked position/repertoire exposure before game, not unknown subjective prep; compare sound decision rate and loss residual in unfamiliar vs matched familiar choices, state exposure scope.

**Denominator:** Independent discretionary decisions in both cohorts with difficulty/clock overlap.

**Stays silent on:** Unknown history called unfamiliar, forced moves, harder novel positions.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Equal quality within difficulty strata must remove apparent unfamiliarity deficit.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


## 24 · Self-awareness and metacognition


### CG-24-01 — Self-evaluation accuracy

**Canonical FIRE:** Player's explicit performance assessment aligns or conflicts with verified relevant game evidence.

**Canonical MUST NOT FIRE:** Inferring self-assessment from game result or penalizing reasonable qualitative uncertainty.

**Scope:** player · **Needs:** AS,AG (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS, AG.


**Observable / fires when:** Before review ask player estimate game performance or phase-specific quality in explicit bands, compare to verified matched evidence and uncertainty; grade overlap/calibration, not emotion.

**Denominator:** Independent self-evaluation prompts with reliable reference and same target scale.

**Stays silent on:** Game result alone, reasonable uncertainty, unsupported benchmark.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Accurate low confidence interval overlapping evidence should not be scored wrong.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-24-02 — Confidence calibration

**Canonical FIRE:** Explicit confidence judgments track actual correctness over sufficiently many independent tested decisions.

**Canonical MUST NOT FIRE:** Clock speed as confidence, one response or unrecorded confidence.

**Scope:** player · **Needs:** AS,AG (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS, AG.


**Observable / fires when:** Capture probability of correctness before feedback; compare first-attempt binary correctness with stated probabilities via Brier score and signed calibration gap by confidence bin, with uncertainty.

**Denominator:** Independent graded decisions with pre-feedback numeric confidence, group by task difficulty; skip missing.

**Stays silent on:** Speed as confidence, single response, post-feedback rating.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Synthetic 80% confidence/80% observed calibration should beat 90%/40%; change confidence only, correctness unchanged.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-24-03 — Strength awareness

**Canonical FIRE:** Player explicitly identifies strengths that are supported by reliable skill evidence.

**Canonical MUST NOT FIRE:** Guessing player belief, unsupported strength benchmark or vague self-description.

**Scope:** player · **Needs:** AS,AG (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS, AG.


**Observable / fires when:** Ask player select strongest skills from defined list before showing profile; compare selected categories with opportunity-adjusted validated peer/personal benchmark and credible intervals; record supported, contradicted, unknown.

**Denominator:** Independent self-report cycles and assessable selected strengths; report recall of verified strengths separately.

**Stays silent on:** Unvalidated benchmark, generic self-description, guessed belief.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Mask skill evidence => unknown not inaccurate; valid alternative strengths accepted.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-24-04 — Weakness awareness

**Canonical FIRE:** Player explicitly identifies recurring weaknesses supported by eligible evidence.

**Canonical MUST NOT FIRE:** A single loss, self-criticism alone or unvalidated detector treated as ground truth.

**Scope:** player · **Needs:** AS,AG (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS, AG.


**Observable / fires when:** Ask player choose recurring weaknesses before feedback; compare with validated negative skill patterns and opportunities, not rating alone; record agreement and uncertainty.

**Denominator:** Independent reports with assessable weakness categories, plus verified omissions when task requests completeness.

**Stays silent on:** One loss, unsupported detector, self-criticism.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Claimed weakness with sparse evidence must be unknown, not contradicted.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-24-05 — Mistake explanation

**Canonical FIRE:** Player explains the causal chess mechanism of a verified error and why alternative works in a task.

**Canonical MUST NOT FIRE:** Repeating engine evaluation or generic advice, alternative valid explanation rejected, or no explanation elicited.

**Scope:** player · **Needs:** AS,TACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS.


**Observable / fires when:** Ask player after showing error but before solution to identify causal mechanism and sound alternative; grade valid cause plus alternative using independent proof/rubric. Selected explanation = recognition, generated explanation separate.

**Denominator:** Independent verified-error tasks with elicited explanation and unassisted attempt.

**Stays silent on:** Generic engine number, no reason, rejecting valid alternate explanation.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Same correct move with wrong mechanism must not receive explanation credit.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-24-06 — Opponent-intention understanding

**Canonical FIRE:** Player identifies credible opponent plan/threat supported by position in assessment, distinguishing possibilities from certainty.

**Canonical MUST NOT FIRE:** Assuming actual opponent thoughts, guessing from PGN or unsupported speculative plan.

**Scope:** player · **Needs:** AS,TH,PLAN (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS, PLAN.


**Observable / fires when:** Ask identify credible opponent threat/objective and whether forced or possible; grade using legal threat/plan witnesses and accepted alternatives. Never claim actual opponent private intent.

**Denominator:** Independent prompts with determinate credible possibilities or explicitly ambiguous reference.

**Stays silent on:** PGN inference, speculative certainty, assuming actual thoughts.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Two viable opponent plans accepted if task asks possibility; certainty claim unsupported graded separately.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-24-07 — Candidate-move awareness

**Canonical FIRE:** Player lists or identifies relevant viable alternatives in explicit candidate exercise.

**Canonical MUST NOT FIRE:** PGN alone, requiring exhaustive legal list or omitting redundant equivalent move.

**Scope:** player · **Needs:** AS,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS.


**Observable / fires when:** Before hints let player generate relevant candidate moves on board, group by viable mechanism/equivalence class; grade coverage and optionally ranking with rubric. Reuse 15-08 but positive outcome.

**Denominator:** Independent candidate tasks and required candidate classes.

**Stays silent on:** PGN alone, exhaustive legal list, redundant equivalent alternatives.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Alternate move in same class counted; adding irrelevant move not equivalent to covering missing class.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-24-08 — Calculation self-awareness

**Canonical FIRE:** Player explicitly recognizes uncertainty or limits of calculation and calibrates them to tested results.

**Canonical MUST NOT FIRE:** Long thinking, incorrect move or self-reported uncertainty alone without comparison.

**Scope:** player · **Needs:** AS,AG (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS, AG.


**Observable / fires when:** Before feedback ask certainty about submitted line and where uncertainty begins; compare stated probability/limit with independent line/branch accuracy and actual first failed decision. Report calibration and localization separately.

**Denominator:** Independent submitted lines with pre-feedback uncertainty and verified grading.

**Stays silent on:** Long thinking, wrong answer alone, uncertainty without comparison.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Actor correctly predicts branch uncertainty even when first move correct; calibration must use branch outcome, not just move.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-24-09 — Lesson comprehension

**Canonical FIRE:** Correctly explains or applies a lesson's core concept in an independent check.

**Canonical MUST NOT FIRE:** Watching lesson, clicking completion, verbatim copying or assisted response treated as mastery.

**Scope:** player · **Needs:** AS (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS.


**Observable / fires when:** After lesson serve novel unaided item testing core concept (reason and/or application per objective); grade independent response before hints; immediate comprehension distinct from retention.

**Denominator:** Independent lesson-linked first assessment attempts with known exposure and valid item.

**Stays silent on:** Completion clicks, copying, assistance as mastery.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Complete video and fail novel item: no comprehension credit from view event.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-24-10 — Concept application

**Canonical FIRE:** Uses learned principle correctly in a novel eligible position where it matters.

**Canonical MUST NOT FIRE:** Exact memorized task, rigid principle despite tactical exception or incidental move.

**Scope:** player · **Needs:** AS,H,TACT,PLAN (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS, H, PLAN.


**Observable / fires when:** Find dated learning event then independently eligible novel position with same concept mechanism; grade sound use and rejection of inappropriate use, record transfer in tasks vs real game separately.

**Denominator:** Independent unseen or functionally distinct eligible opportunities after learning, including valid nonapplication controls.

**Stays silent on:** Memorized task, incidental move, rigid principle against tactic.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Same motif but refutable in new position; correct rejection counts discrimination not miss.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-24-11 — Independent correction

**Canonical FIRE:** After being shown a verified mistake but not solution, independently finds sound correction and preferably explains it.

**Canonical MUST NOT FIRE:** Solution already revealed, hint-assisted correction scored independent, or equivalent valid correction rejected.

**Scope:** player · **Needs:** AS,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS.


**Observable / fires when:** After revealing error but not answer, record first unassisted correction and optional reason; accept any verified sound correction addressing error; separate cue from solution exposure.

**Denominator:** Independent error-revisit tasks with no prior solution/hint since error, or exposure flagged.

**Stays silent on:** Solution shown, hint-assisted, valid alternate rejected.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Expose solution before attempt; independent flag must be false regardless of correctness.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-24-12 — Post-game reflection quality

**Canonical FIRE:** Identifies relevant causal turning points, alternatives and actionable lesson consistent with actual game evidence.

**Canonical MUST NOT FIRE:** Length of reflection, self-blame, repeating result or irrelevant engine numbers.

**Scope:** player · **Needs:** AS,H,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS, H.


**Observable / fires when:** Ask player identify turning point(s), mechanism, better alternative and actionable lesson before report; grade against independently reviewed causal transitions, multiple valid turning points accepted; component scores separate.

**Denominator:** Independent post-game reflections with verified complete evidence and elicited components.

**Stays silent on:** Length, self-blame, engine numbers, unrelated lesson.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** Long generic reflection scores below short accurate cause/alternative; alternate valid turning point accepted.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-24-13 — Perceived-versus-actual weakness

**Canonical FIRE:** Explicit stated weakness meaningfully diverges from a reliable opportunity-adjusted skill profile or impact analysis.

**Canonical MUST NOT FIRE:** No self-report, insufficient skill evidence, subjective goals dismissed or arbitrary score differences.

**Scope:** player · **Needs:** AS,AG (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS, AG.


**Observable / fires when:** Compare explicit stated priority weakness with validated opportunity-adjusted profile and estimated impact under player's own goals; identify significant mismatch only with credible evidence and comparable categories, label disagreement not diagnosis.

**Denominator:** Independent self-report/profile pairs with sufficient evidence and declared goal; uncertainty propagated.

**Stays silent on:** Missing report, sparse profile, arbitrary score gap, subjective goal conflict.

**Lichess theme:** none for this construct.

**Negative control and how to falsify:** User chooses endgame practice as personal goal while tactical bottleneck exists; do not label goal wrong without claim of actual weakest skill.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.
