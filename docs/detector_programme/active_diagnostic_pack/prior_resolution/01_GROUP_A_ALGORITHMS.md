# Group A — 114 decision procedures

**Source:** `waived_rows_group_a_algorithms.md`. Proposed per-ID handoff; read `00_SHARED_MEASUREMENT_CONTRACTS.md` first. Original canonical FIRE and MUST NOT FIRE wording is quoted as supplied. No code, engine or production test has been executed.

Algorithms are in decision order; semicolon-separated conditions are conjunctive unless an explicit alternative is given. A move-level event and player-level rate are separate. Rows with missing evidence remain blocked, not fabricated. Each row provides its own negative case and refutation test.


## 05 · Attention and board awareness


### CG-05-01 — Tunnel-vision pattern

**Canonical FIRE:** While pursuing a locally identifiable threat or plan, repeatedly misses unrelated salient threats elsewhere despite a viable response.

**Canonical MUST NOT FIRE:** Any blunder during an attack, forced concessions or unknown attention direction; do not claim gaze or thoughts.

**Scope:** player · **Needs:** TH,ACT,H (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add ACT, H.


**Procedure / fires when:** Collect missed-threat events from 05-02; require a concurrent identifiable own objective in a disjoint region, unrelated to the threat; compare misses on eligible remote vs local threats while pursuing objectives, matched by difficulty and clock. Fire only on repeated excess remote misses across games.

**Stays silent on:** Attack where threat is answered by counterplay; forced loss; objective not identifiable.

**Lichess theme:** none.

**Negative control and how to falsify:** Matched actor with same overall error rate but no remote concentration must stay negative; audit region and objective assignments.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-05-02 — Opponent-threat neglect

**Canonical FIRE:** A concrete opponent threat existed before the move, could reasonably be addressed, and the chosen move fails to address it or create sufficient counter-threat.

**Canonical MUST NOT FIRE:** Harmless attacks, unavoidable threats, sound counterplay, or threats first created after the move.

**Scope:** move · **Needs:** TH,Q (implicit BOARD for chess decisions).

**Feasibility:** Move-level procedure — verify proof/candidate providers.


**Procedure / fires when:** Enumerate concrete opposing threats existing at B using legal threat hypotheses and prove their payoff if ignored; find sound legal responses; test actual m for survival of the same mechanism or sufficient counter-threat. Fire neglect only if a preventable threat remains actionable and meaningful loss follows under verified reply.

**Stays silent on:** Threat created by m, no viable defense, harmless attack, sound counterplay.

**Lichess theme:** defensiveMove (candidate positives only).

**Negative control and how to falsify:** A matched position with the same geometry but adequate counterplay must not fire; verify threat witness and saving move independently.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-05-10 — Last-move awareness

**Canonical FIRE:** Fails to address a meaningful new threat or opportunity specifically created by the opponent's immediately preceding move.

**Canonical MUST NOT FIRE:** Threat already present and unchanged, harmless last move or an unavoidable consequence.

**Scope:** move · **Needs:** TH,H,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add H.


**Procedure / fires when:** Replay previous opponent move from actual predecessor; compare threat/available-gain mechanism IDs before and after; require new or materially strengthened actionable mechanism and sound response; fire if m neglects that mechanism with attributable cost.

**Stays silent on:** Old unchanged threat, forced loss, harmless new attack.

**Lichess theme:** none.

**Negative control and how to falsify:** Move a different piece with no change to threat graph; firing would refute novelty test.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-05-14 — Repeated oversight

**Canonical FIRE:** The same concrete overlooked mechanism recurs across independent eligible positions after accounting for shared tactical sequences.

**Canonical MUST NOT FIRE:** Duplicate tags on one combination, generic repeated losses, or unrelated mistakes with same evaluation loss.

**Scope:** player · **Needs:** H,TH (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add H.


**Procedure / fires when:** Group verified oversight events by mechanism fingerprint (motif, threatened asset, missed defensive relation), collapse shared combinations and duplicate games; compare repeated misses to independent eligible occurrences; report counts and rate with uncertainty.

**Stays silent on:** Same cp_loss, unrelated mechanisms, multiple tags on one combination.

**Lichess theme:** none.

**Negative control and how to falsify:** Duplicate one game 20 times or shuffle mechanism IDs; recurring finding must not arise from duplication or generic errors.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


## 07 · Beginner and fundamental skills


### CG-07-01 — Piece movement knowledge

**Canonical FIRE:** In explicit rule tasks, demonstrates or fails to demonstrate legal movement of a named piece under relevant constraints.

**Canonical MUST NOT FIRE:** Legal PGN moves alone prove mastery; illegal attempts blocked by UI and not recorded; mistakes caused by misunderstanding task.

**Scope:** player · **Needs:** AS (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS.


**Procedure / fires when:** Present rule task with named piece and board; record attempted destination before legality filtering, grade against exact legal moves under stated constraints; separate pure movement from check/pin constraints. Emit demonstrated or failed on completed first attempts, aggregate by piece and constraint.

**Stays silent on:** Legal PGN play, discarded illegal attempts, ambiguous prompt.

**Lichess theme:** none.

**Negative control and how to falsify:** Actor submits illegal moves hidden by UI: telemetry must retain them; exact legal move oracle must agree.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-07-04 — Check awareness

**Canonical FIRE:** Recognizes check and correctly identifies legal resolutions in an assessment or recorded relevant decision.

**Canonical MUST NOT FIRE:** Legal play enforced by the board alone; failure to find best legal response is not necessarily rule ignorance.

**Scope:** player · **Needs:** AS (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS.


**Procedure / fires when:** Present positions both in and out of check; ask check status and legal resolution(s); grade check via board.is_check and resolution via legal move enumeration, independently of best-move evaluation.

**Stays silent on:** Board enforces legality, wrong but legal response, task merely asks best move.

**Lichess theme:** none.

**Negative control and how to falsify:** Correct legal move paired with incorrect check identification must not count as full check awareness.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-07-05 — Checkmate recognition

**Canonical FIRE:** Identifies a legal forced mate at a tested depth, or fails when a meaningful mate opportunity exists and is lost.

**Canonical MUST NOT FIRE:** Checks without mate, equivalent mating routes, or a longer sound mate when measuring only recognition rather than speed.

**Scope:** move+player · **Needs:** MATE,AS (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS.


**Procedure / fires when:** Compute shortest forced mate N via legal AND/OR search or exact oracle; enumerate first moves preserving a forced mate; record selected mate, missed mate or alternate longer mate separately. Aggregate by tested depth and independent attempts.

**Stays silent on:** Checks without mate, equivalent mate, longer mate counted as failure of recognition.

**Lichess theme:** mate, mateIn1/2/3/4/5 (verify actual tags).

**Negative control and how to falsify:** Use positions with same checks but escaping defense; independently verify shortest depth and chosen continuation.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-07-09 — Single-move threat recognition

**Canonical FIRE:** Recognizes a concrete threat executable on the opponent's next turn if not addressed, with a sound response available.

**Canonical MUST NOT FIRE:** Threats needing additional setup, harmless attacks or threats neutralized by stronger counterplay.

**Scope:** move · **Needs:** TH,Q (implicit BOARD for chess decisions).

**Feasibility:** Move-level procedure — verify proof/candidate providers.


**Procedure / fires when:** Restrict TH to consequences on opponent's very next turn; require at least one adequate response; classify actual move by whether it removes or outweighs same threat. Only behavioral execution observed; assessment required for direct recognition.

**Stays silent on:** Two-move setup, harmless attack, sound counter-threat.

**Lichess theme:** defensiveMove (proxy).

**Negative control and how to falsify:** Same attacked square but pinned attacker unable to execute; must not produce threat opportunity.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-07-10 — Two-move threat recognition

**Canonical FIRE:** Recognizes a meaningful threat requiring a two-move attacking continuation through plausible defense, and responds adequately.

**Canonical MUST NOT FIRE:** One-move threats, speculative lines depending on cooperation, or impossible prevention.

**Scope:** move · **Needs:** TH,Q (implicit BOARD for chess decisions).

**Feasibility:** Move-level procedure — verify proof/candidate providers.


**Procedure / fires when:** Require threat proof with minimum two opponent moves through meaningful defenses, no equivalent immediate payoff, and viable prevention now; compare chosen response to threat-neutralizing set.

**Stays silent on:** One-move threat, cooperative line, inevitable loss.

**Lichess theme:** defensiveMove (proxy).

**Negative control and how to falsify:** Add a legal defensive reply that breaks two-move threat; must withdraw proof or abstain.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-07-11 — Development understanding

**Canonical FIRE:** Recognizes a sound opportunity to activate an undeveloped piece in the opening, or shows repeated avoidable delay.

**Canonical MUST NOT FIRE:** Forced defense, already useful piece, sound pawn move or tactical exception to opening principles.

**Scope:** move+player · **Needs:** ACT,Q,H (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add ACT, H.


**Procedure / fires when:** Track original undeveloped minor pieces via replay; find legal development moves that improve useful influence without loss; actual development earns application credit; missed credit requires causal delay/weakness and superior development alternative. Aggregate repeated eligible delays.

**Stays silent on:** Forced defense, sound center pawn move, already useful piece, equivalent plans.

**Lichess theme:** none.

**Negative control and how to falsify:** Sound pawn move or necessary retreat in identical opening setup must not be a miss.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-07-15 — Foundational skill readiness

**Canonical FIRE:** Multiple independently tested core abilities meet agreed proficiency criteria with enough opportunities to support advancement.

**Canonical MUST NOT FIRE:** Displayed rating, one successful puzzle, or filling missing foundational tests with guessed scores.

**Scope:** composite · **Needs:** AS,AG (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS, AG.


**Procedure / fires when:** Require validated essential skill outcomes (movement, check, mate, safety, capture, special rules) with independent tasks across constraints and proficiency lower bounds meeting predeclared curriculum standard; emit readiness only if every essential requirement is met.

**Stays silent on:** Rating, guessed missing grades, single solved puzzle.

**Lichess theme:** none.

**Negative control and how to falsify:** Remove one essential skill's evidence or inject repeated rule failures; readiness must be withheld.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


## 08 · Tactical motifs


### CG-08-14 — Deflection

**Canonical FIRE:** Forces or induces a defender away from a specific duty, and exploiting that abandoned duty is central to the gain.

**Canonical MUST NOT FIRE:** A defender merely moving, capture of defender labeled deflection without displacement, or a follow-up unrelated to its duty.

**Scope:** move · **Needs:** TACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Move-level procedure — verify proof/candidate providers.


**Procedure / fires when:** Identify defender d and duty asset/square x before move; prove a forcing line induces d to leave duty without capturing d, then exploits x. Enumerate relevant replies and link payoff to lost duty using attack/defense graph and legal continuations.

**Stays silent on:** Defender just moves, captured defender, unrelated gain.

**Lichess theme:** deflection.

**Negative control and how to falsify:** Replace defended target with harmless empty square or alternative adequate defender; same forcing move must not prove deflection.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-08-15 — Decoy

**Canonical FIRE:** Lures an enemy piece onto a specific unfavorable square where a concrete follow-up becomes possible.

**Canonical MUST NOT FIRE:** Any forced move or capture without destination-specific consequence, or merely diverting a defender from a duty.

**Scope:** move · **Needs:** TACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Move-level procedure — verify proof/candidate providers.


**Procedure / fires when:** Find induced opponent move to destination x; prove subsequent tactic specifically uses x (fork, pin, mate, capture), and credible alternative defense cannot avoid equivalent payoff; record destination witness.

**Stays silent on:** Forced move with payoff independent of destination, mere duty removal.

**Lichess theme:** attraction (overlap, not exact decoy label).

**Negative control and how to falsify:** Use same lure but alternate square with no tactical follow-up; destination-dependent claim must fail.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-08-16 — Attraction

**Canonical FIRE:** An offered capture, exchange or forcing move draws a target onto a square necessary for the ensuing tactic; decoy is a related label.

**Canonical MUST NOT FIRE:** Target moving to an arbitrary square, payoff independent of destination or no credible follow-up.

**Scope:** move · **Needs:** TACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Move-level procedure — verify proof/candidate providers.


**Procedure / fires when:** Detect offered capture/exchange or forcing invitation; trace target onto necessary square; verify continuation uses target location and offer is sound under best feasible replies. Reuse 08-15 witness with offer subtype; allow overlapping tags but one episode.

**Stays silent on:** Arbitrary target displacement or cooperation-only payoff.

**Lichess theme:** attraction.

**Negative control and how to falsify:** Remove offer or alter destination to safe square; original attraction proof must not survive.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-08-27 — Promotion combination

**Canonical FIRE:** A concrete forcing sequence makes promotion or its threat decisive to a material or mating outcome.

**Canonical MUST NOT FIRE:** An ordinary advancing pawn with no forced tactical payoff, or promotion unrelated to the combination.

**Scope:** move · **Needs:** TACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Move-level procedure — verify proof/candidate providers.


**Procedure / fires when:** Trace identified pawn through legal forcing tree; prove promotion or credible imminent promotion changes opponent replies and causes decisive material/mate outcome. Include underpromotion options and defender alternatives.

**Stays silent on:** Routine advance, unrelated promotion, speculative race.

**Lichess theme:** promotion (subset), advancedPawn (proxy).

**Negative control and how to falsify:** Block promotion while preserving unrelated gain; promotion-attributed label must disappear.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-08-28 — Perpetual check

**Canonical FIRE:** A repeatable checking mechanism secures a draw against best feasible defense; tactical success includes recognizing or allowing it where consequential.

**Canonical MUST NOT FIRE:** Several checks without sustainable repetition or draw, checkmate instead, or optional repetition that sacrifices a clear win when labeled successful.

**Scope:** move+player · **Needs:** TACT,H,TB (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add H, TB.


**Procedure / fires when:** Search checking cycles on full repetition identity (side, rights, en passant); verify defender cannot escape into a loss for checking side and repetition/draw is enforceable; check history and draw rules; assess whether choosing/allowing draw preserves or loses prior outcome.

**Stays silent on:** One optional cycle, mate, escapable checks, draw thrown away from win labeled success.

**Lichess theme:** none.

**Negative control and how to falsify:** Add one safe escape reply or a non-repeating rights change; no perpetual proof. Compare exact small endings.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-08-29 — Windmill combination

**Canonical FIRE:** Repeated alternating discovered checks and captures exploit a recurring forced king response, yielding material or other decisive benefit.

**Canonical MUST NOT FIRE:** Single discovered check, a series of checks without the recurring mechanism, or no useful payoff.

**Scope:** move+player · **Needs:** TACT,H (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add H.


**Procedure / fires when:** Track at least two repetitions of discovered check/forced king movement and intervening capture by uncovering piece; verify legal branches and material or decisive payoff from recurring pattern; preserve episode ID.

**Stays silent on:** Single discovered check, voluntary king shuffle, no gain.

**Lichess theme:** discoveredCheck (proxy).

**Negative control and how to falsify:** Break one forced king response while keeping checks; windmill proof must fail.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-08-31 — Sacrificial combination

**Canonical FIRE:** Voluntary material investment enables a concrete forcing sequence with adequate compensation or decisive payoff.

**Canonical MUST NOT FIRE:** Forced material loss, equal exchange, unsound sacrifice, or payoff only after opponent cooperation.

**Scope:** move · **Needs:** TACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Move-level procedure — verify proof/candidate providers.


**Procedure / fires when:** Identify voluntary material offer with a sound non-sacrificial alternative or avoidable loss; enumerate acceptance/decline; prove compensation or decisive forcing gain attributable to invested piece, using material ledger and legal tree.

**Stays silent on:** Forced loss, equal exchange, unsound offer, cooperation-only gain.

**Lichess theme:** sacrifice.

**Negative control and how to falsify:** Refutable lookalike sacrifice with same initial material loss must not qualify; test against stronger defense.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-08-32 — Counter-tactic

**Canonical FIRE:** Responds to a real opponent tactic or threat with a distinct sound tactical resource that neutralizes or outweighs it.

**Canonical MUST NOT FIRE:** Ordinary defense, irrelevant counterattack, or a tactic played when no consequential opposing threat exists.

**Scope:** move · **Needs:** TH,TACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Move-level procedure — verify proof/candidate providers.


**Procedure / fires when:** Require existing real opposing tactic, viable response; prove distinct own tactical mechanism played, neutralizing or outweighing threat under relevant replies. Link both threat IDs and compare to ordinary defenses.

**Stays silent on:** No opposing threat, unrelated attack, insufficient counterplay.

**Lichess theme:** defensiveMove (proxy).

**Negative control and how to falsify:** Keep own tactic but remove opponent threat; counter-tactic must disappear while motif remains.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-08-34 — Exchange sacrifice

**Canonical FIRE:** Voluntarily gives a rook for a minor piece (possibly with additional material) with identifiable compensation or a forcing goal; classify soundness separately.

**Canonical MUST NOT FIRE:** Forced rook loss, rook traded for equivalent major material, or generic pawn sacrifice.

**Scope:** move · **Needs:** TACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Move-level procedure — verify proof/candidate providers.


**Procedure / fires when:** Trace voluntary rook-for-minor transaction (including extra pawns), record compensation mechanism separately from soundness; require credible positional/forcing goal and an alternative avoiding involuntary loss.

**Stays silent on:** Rook forced lost, major-piece exchange, equal material unrelated to rook-minor transaction.

**Lichess theme:** sacrifice (proxy).

**Negative control and how to falsify:** Rook trapped with forced loss to bishop must not count voluntary; equal exchange negative.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-08-36 — Mating net

**Canonical FIRE:** A coordinated arrangement restricts king escape and creates a concrete forced or compelling mating threat, central to the move sequence.

**Canonical MUST NOT FIRE:** King exposure alone, ordinary check, speculative attack without credible mate or an unrelated material tactic.

**Scope:** move · **Needs:** MATE,TACT (implicit BOARD for chess decisions).

**Feasibility:** Move-level procedure — verify proof/candidate providers.


**Procedure / fires when:** Map enemy king escape squares, blockers and attacks; identify at least two functionally cooperating attacking pieces and prove mating threat via legal response search. Fire only if confinement is necessary to the mating mechanism.

**Stays silent on:** Exposed king, ordinary check, speculative attack.

**Lichess theme:** mate (proxy), exposedKing (proxy).

**Negative control and how to falsify:** Free a flight square with legal escape and no mate; mere net geometry must not fire.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-08-37 — Tactical opportunity recognition

**Canonical FIRE:** A meaningful sound tactic is available; player selects a move realizing it or an equivalent tactical solution, or misses it when the gain is forgone.

**Canonical MUST NOT FIRE:** Tactic only against inferior replies, equivalent non-tactical win treated as miss, or no reasonable chance to identify it under assessment policy.

**Scope:** move · **Needs:** TACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Move-level procedure — verify proof/candidate providers.


**Procedure / fires when:** Enumerate sound consequential tactical solutions before m; credit equivalent gain regardless of motif; miss only if actual m forfeits verified payoff without equal non-tactical alternative. Record opportunity even when missed.

**Stays silent on:** Tactic works only against weak reply, equally good quiet solution.

**Lichess theme:** advantage/crushing/mate (sampling only).

**Negative control and how to falsify:** Multiple equivalent winning alternatives must not be marked missed; audit denominator independently.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-08-38 — Tactical false positive

**Canonical FIRE:** In assessment the player asserts a tactic that fails, or in games chooses a move whose apparent tactical idea is concretely refuted; label intent uncertain.

**Canonical MUST NOT FIRE:** Any bad move with no identifiable tactical mechanism, sound practical sacrifice, or a correct line with alternate execution.

**Scope:** move+player · **Needs:** TACT,AS,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS.


**Procedure / fires when:** In assessment record submitted tactical mechanism/line; refute with legal defense. In games label only objectively identifiable attempted mechanism (e.g. apparent fork) with explicit refutation; do not assert intention. Fire on refuted mechanism with avoidable cost.

**Stays silent on:** Generic blunder, valid sacrifice, alternative execution.

**Lichess theme:** none.

**Negative control and how to falsify:** Bad quiet move with no tactical witness must not fire; plausible but sound sacrifice must stay silent.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-08-39 — Tactical execution failure

**Canonical FIRE:** After correctly initiating a combination, a later independent choice unnecessarily loses its available payoff.

**Canonical MUST NOT FIRE:** Opponent changes position such that original line is no longer valid, forced reply or equivalent continuation.

**Scope:** player · **Needs:** TACT,H,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add H.


**Procedure / fires when:** Create combination episode at verified initiating move; after every actual opponent response reprove remaining payoff and sound continuations; fire once when a later discretionary choice loses still-available payoff.

**Stays silent on:** Plan invalidated by opponent, forced reply, equivalent continuation.

**Lichess theme:** none.

**Negative control and how to falsify:** Replay same start with different defense removing original line; must not blame later player move unless fresh opportunity proven.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-08-40 — Tactical depth

**Canonical FIRE:** Demonstrated success or failure on tactics whose consequential solution requires the specified number of moves against relevant defenses.

**Canonical MUST NOT FIRE:** Counting forced cleanup after the decisive point, guessing depth from game moves, or assuming long engine PV means difficult tactic.

**Scope:** move+player · **Needs:** TACT,AS (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add AS.


**Procedure / fires when:** Use bounded AND/OR proof to find minimum attacker decisions until decisive payoff, excluding forced cleanup; record proof depth and branches, grade actual move or full assessment by outcome. If shortest proof unresolved, depth unknown.

**Stays silent on:** Long PV, recapture cleanup, guessed internal calculation.

**Lichess theme:** short/long/veryLong (length proxy only).

**Negative control and how to falsify:** Same decisive tactic plus appended forced captures must retain same depth bin.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-08-41 — Tactical defense

**Canonical FIRE:** A real preventable tactical threat exists and player neutralizes it or chooses sufficient counterplay; miss if avoidably permits payoff.

**Canonical MUST NOT FIRE:** Harmless pattern, unavoidable tactic or better counterattack labeled failure.

**Scope:** move · **Needs:** TH,TACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Move-level procedure — verify proof/candidate providers.


**Procedure / fires when:** Find verified opposing tactical mechanism and sound prevention set; actual m succeeds if eliminates or outweighs mechanism; misses if it permits same avoidable payoff. Deduplicate same threat.

**Stays silent on:** Harmless pattern, forced loss, superior counterattack.

**Lichess theme:** defensiveMove (candidate positives).

**Negative control and how to falsify:** A quiet saving move outside PV must count; threat already inevitable must be ineligible.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-08-42 — Hidden tactic recognition

**Canonical FIRE:** Recognizes a sound non-obvious tactic whose decisive mechanism is not an immediate routine capture/check, under a defined difficulty standard.

**Canonical MUST NOT FIRE:** Every long tactic, obvious forced mate, or unsupported claim that a pattern was hidden to the player.

**Scope:** move+player · **Needs:** TACT,DIFF (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add DIFF.


**Procedure / fires when:** Require verified tactic whose key is nonroutine (quiet or concealed mechanism) plus independently calibrated difficulty for reference skill; credit sound equivalent solutions; otherwise label only quiet tactic, not hidden.

**Stays silent on:** Long obvious forced mate, difficulty inferred from m.

**Lichess theme:** quietMove (proxy).

**Negative control and how to falsify:** Obvious quiet mate at low empirical difficulty must not qualify hidden; verify rating-stratified difficulty.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-08-43 — Multiple-threat handling

**Canonical FIRE:** Addresses two or more independently meaningful threats through a sound response or necessary prioritization.

**Canonical MUST NOT FIRE:** One threat expressed multiple ways, harmless attacks or position where no adequate response exists.

**Scope:** move · **Needs:** TH,Q (implicit BOARD for chess decisions).

**Feasibility:** Move-level procedure — verify proof/candidate providers.


**Procedure / fires when:** Enumerate distinct meaningful opponent threat IDs (target/mechanism); find sound move that answers both or correctly prioritizes with least unavoidable loss; compare m to viable responses and verify actual residual threat.

**Stays silent on:** Same threat duplicated, harmless threat, no adequate choice.

**Lichess theme:** defensiveMove (proxy).

**Negative control and how to falsify:** Two tags on same threatened queen must yield one threat; unavoidable double loss not a failure.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-08-44 — Tactical anticipation

**Canonical FIRE:** A sound move prevents a specific plausible future tactical threat that would otherwise be available, without unnecessary cost.

**Canonical MUST NOT FIRE:** Generic prophylaxis, imagined threat against cooperative moves, or claiming player intent from preventative outcome alone.

**Scope:** move · **Needs:** TH,TACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Move-level procedure — verify proof/candidate providers.


**Procedure / fires when:** Compare sound candidate continuations: played quiet move disables specific plausible opponent setup and follow-up tactic that would exist after a reasonable non-preventive alternative; prove target mechanism and absence after m without illegal null moves.

**Stays silent on:** Imagined cooperative threat, generic improvement, unsupported intent.

**Lichess theme:** none.

**Negative control and how to falsify:** Change defender so tactic never works in either branch; prevention claim must vanish.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


## 09 · Checkmate patterns


### CG-09-03 — Mate in three

**Canonical FIRE:** Shortest forced mate requires exactly three moves by the mating side; chosen continuation preserves the required mate for execution credit.

**Canonical MUST NOT FIRE:** Shorter mate, unforced line, or confusing three plies with three moves.

**Scope:** move · **Needs:** MATE (implicit BOARD for chess decisions).

**Feasibility:** Move-level procedure — verify proof/candidate providers.


**Procedure / fires when:** Exhaust legal mate search for N=1,2,3 attacker turns; opportunity iff minimum proven N=3; credit m preserving mate within remaining two attacker turns, separate slower forced mate from failure of recognition.

**Stays silent on:** Mate in 1/2, unforced PV, confusing plies.

**Lichess theme:** mateIn3.

**Negative control and how to falsify:** Exact brute-force oracle on bounded fixtures; shorter mate labeled three refutes.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-09-04 — Mate in four or more

**Canonical FIRE:** A verified forced mate of at least four moves exists under best defense; distinguish finding it from merely retaining a win.

**Canonical MUST NOT FIRE:** Speculative attack, uncertain mate evaluation, shorter mate or a sound win labeled a major error solely for missing a deep mate.

**Scope:** move · **Needs:** MATE,Q (implicit BOARD for chess decisions).

**Feasibility:** Move-level procedure — verify proof/candidate providers.


**Procedure / fires when:** Prove shortest mate >=4 by excluding 1–3 and establishing a deeper forced mate or trusted exact DTM; record depth lower/upper bound and preservation by m. A sound non-mate win is not major error merely for not selecting mate.

**Stays silent on:** Unproven mate, shorter mate, winning alternate path.

**Lichess theme:** mateIn4, mateIn5 (check export tags).

**Negative control and how to falsify:** Mate in 2 plus long PV must not classify deep; unknown proof remains abstained.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-09-15 — Damiano's mate

**Canonical FIRE:** Queen delivers a close-range mate supported by an advanced friendly pawn on the adjacent file, typically against a confined edge king.

**Canonical MUST NOT FIRE:** Any queen-pawn attack, pawn not supporting the mating square, or missing mating confinement.

**Scope:** move · **Needs:** MATE,TACT (implicit BOARD for chess decisions).

**Feasibility:** Move-level procedure — verify proof/candidate providers.


**Procedure / fires when:** At actual or verified final mate require checking queen adjacent to king, pawn on adjacent file supports mating queen, king confined; verify pawn role via legal capture/escape witnesses. Use narrow source convention and coach adjudicate variants.

**Stays silent on:** Queen-pawn attack without mate or pawn support.

**Lichess theme:** none.

**Negative control and how to falsify:** Remove supporting pawn in legal matched fixture so queen can be captured; motif must fail.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-09-16 — Legal's mate

**Canonical FIRE:** The characteristic opening combination exposes or offers the queen while minor pieces deliver forced mate, typically bishops/knights against an uncastled king.

**Canonical MUST NOT FIRE:** Any queen sacrifice followed by mate or an opening trap where queen capture is not central to the mating mechanism.

**Scope:** move+player · **Needs:** MATE,H,TACT (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add H.


**Procedure / fires when:** In early game find queen offer (typically pinned minor piece moves), opponent capture branch and forced minor-piece mate with uncastled king; require offer central to trap, handle declined offer separately; verify all defenses before calling combination sound.

**Stays silent on:** Any queen sacrifice with unrelated mate, unsound trap against best defense.

**Lichess theme:** none.

**Negative control and how to falsify:** Same queen offer but opponent has safe refutation; label trap attempt, not proven forced Legal mate.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-09-20 — Rook and bishop mate

**Canonical FIRE:** Rook and bishop jointly deliver or constrain the final mate with both playing necessary roles.

**Canonical MUST NOT FIRE:** Bishop elsewhere without essential control, or ordinary rook mate.

**Scope:** move · **Needs:** MATE,TACT (implicit BOARD for chess decisions).

**Feasibility:** Move-level procedure — verify proof/candidate providers.


**Procedure / fires when:** Verify terminal mate and rook/bishop participation; enumerate king escapes, captures and interpositions; prove each piece provides nonredundant constraint or checking/support duty. Match actual final pattern, or forced tree for opportunity.

**Stays silent on:** Bishop incidental, rook mates unaided.

**Lichess theme:** pillsburysMate/morphysMate/operaMate (subtypes; verify tag spelling).

**Negative control and how to falsify:** Add or remove redundant bishop in legal fixture; ordinary rook mate must not qualify.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-09-26 — Scholar's mate defense

**Canonical FIRE:** Prevents or answers the recognizable early queen-bishop attack on f7/f2 before a feasible quick mate occurs, without needless concession.

**Canonical MUST NOT FIRE:** Any f-pawn defense, nonexistent threat, or merely surviving because opponent misses mate.

**Scope:** move · **Needs:** TH,Q,H (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add H.


**Procedure / fires when:** Opening f7/f2 attack involving enemy queen+bishop; verify immediate or feasible quick mate threat through legal continuations; enumerate non-conceding defenses, credit actual one; miss only if allows proven mate mechanism.

**Stays silent on:** Routine f-pawn defense, threat absent, survival through opponent mistake.

**Lichess theme:** attackingF2F7 (proxy).

**Negative control and how to falsify:** Same queen/bishop shape but covered mating square; no opportunity.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-09-31 — Failure to convert overwhelming material

**Canonical FIRE:** A clearly winning material/position advantage with realistic mating resources is lost, drawn or squandered by avoidable play.

**Canonical MUST NOT FIRE:** Timeout or disconnect reported as board failure, forced theoretical draw, material count without genuine winning prospects.

**Scope:** player · **Needs:** H,TB,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add H, TB.


**Procedure / fires when:** Track objectively won mating-material episode using exact WDL or stable verified winning evidence; require independent avoidable outcome-changing move, actual termination reason and final board state; record loss/draw of win separately from timeout.

**Stays silent on:** Theoretical draw, insufficient mating resources, flag/disconnect.

**Lichess theme:** none.

**Negative control and how to falsify:** Known drawn wrong-bishop ending with material edge must not qualify; exact won-to-drawn example must.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


## 10 · Openings


### CG-10-01 — Opening repertoire strength

**Canonical FIRE:** Records quality and outcomes from meaningful samples in a recognizable opening family, adjusted for context.

**Canonical MUST NOT FIRE:** Raw win rate alone, tiny samples, transpositions counted twice or losses decided far later attributed to opening.

**Scope:** player · **Needs:** OPEN,H,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add OPEN, H.


**Procedure / fires when:** Group games by canonical opening family and color after transposition normalization; compute opening-window sound-choice rate and player-relative outcome/eval at boundary, separate game result, match rating/time/difficulty; require uncertainty/sample coverage.

**Stays silent on:** Raw win rate, tiny samples, late blunders blamed on opening.

**Lichess theme:** none.

**Negative control and how to falsify:** Keep opening moves identical but randomize late results; opening quality must not change.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-10-02 — Opening repertoire coverage

**Canonical FIRE:** A common relevant opponent response leads to a position the player has demonstrably prepared or handled competently; gap if repeated relevant responses lack such evidence.

**Canonical MUST NOT FIRE:** Rare irrelevant lines, unknown prep, or assuming every unplayed response is a knowledge gap.

**Scope:** player · **Needs:** OPEN,AS,H (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add OPEN, AS, H.


**Procedure / fires when:** Estimate common opponent branches from external opening corpus within declared rating/time pool; at reached repertoire nodes count relevant reply branches with demonstrated competent response/prep; distinguish never assessed from repeated observed failures.

**Stays silent on:** Rare branches, unseen prep labeled ignorance.

**Lichess theme:** none.

**Negative control and how to falsify:** Unplayed but explicitly studied branch must count prep; unseen branch without evidence stays unknown.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-10-03 — Opening depth

**Canonical FIRE:** Player demonstrably sustains competent play through known repertoire positions to a meaningful branching point.

**Canonical MUST NOT FIRE:** Number of book moves alone, forced moves, transpositions mistaken for unfamiliarity or memorization claimed without evidence.

**Scope:** player · **Needs:** OPEN,H (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add OPEN, H.


**Procedure / fires when:** Traverse personal known-position graph until verified novelty/meaningful branch; count independent sound choices and depth per game, stop forced chains from inflating demonstrated depth. Summarize distribution over families.

**Stays silent on:** Book ply count, forced moves, transpositions treated new.

**Lichess theme:** none.

**Negative control and how to falsify:** Insert forced recapture sequence; independent depth must not rise solely due to it.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-10-04 — Opening recall failure

**Canonical FIRE:** In a previously studied or demonstrated repertoire position, fails to reproduce or identify an intended sound line when asked, or repeatedly makes a known inferior deviation.

**Canonical MUST NOT FIRE:** Unstudied position, sound alternative, deliberate repertoire change or claim of forgetting based only on PGN.

**Scope:** player · **Needs:** OPEN,AS,H,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add OPEN, AS, H.


**Procedure / fires when:** Match prior study/competent exposure dated before decision to position identity and intended sound repertoire alternatives. Grade explicit recall task or repeated inferior deviation; game result label execution failure, not forgetting.

**Stays silent on:** Unstudied position, sound alternative, deliberate change.

**Lichess theme:** none.

**Negative control and how to falsify:** Sound new repertoire move must not count recall failure; remove study timestamp => unknown.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-10-05 — Opening understanding

**Canonical FIRE:** Can explain or execute typical plans in representative positions, including plausible deviations.

**Canonical MUST NOT FIRE:** Memorized moves alone, unrelated strategic success, or one unusual variation not representative of the opening.

**Scope:** player · **Needs:** OPEN,AS,PLAN (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add OPEN, AS, PLAN.


**Procedure / fires when:** Use reviewed representative repertoire structures with plausible deviations; ask objective and independent implementing move/line; compare to valid plan-action pairs, aggregate varied new positions.

**Stays silent on:** Memorized line, unrelated tactic, one unusual position.

**Lichess theme:** none.

**Negative control and how to falsify:** Actor reproduces book but fails novel plan tasks; understanding cannot be awarded on book alone.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-10-06 — Opening deviation handling

**Canonical FIRE:** At a verified departure from familiar theory/repertoire, makes sound or avoidably inferior independent choices in the following position.

**Canonical MUST NOT FIRE:** An unfamiliar move order reaching known position, forced continuation or unknown personal repertoire treated as known.

**Scope:** player · **Needs:** OPEN,H,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add OPEN, H.


**Procedure / fires when:** Find first true out-of-repertoire node using position keys and prior exposure; score next 3 independent player choices (proposed window, test sensitivity), relative to sound alternatives and matched difficulty; exclude forced moves.

**Stays silent on:** Transposed familiar position, unknown repertoire, forced moves.

**Lichess theme:** none.

**Negative control and how to falsify:** Same position via alternate move order must not trigger deviation.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-10-08 — Opening trap recognition

**Canonical FIRE:** Identifies and exploits an actual unsound opening move through its concrete trapping/refutation mechanism.

**Canonical MUST NOT FIRE:** Playing a memorized line against sound defense, unrelated tactic, or trap attempt that is itself unsound.

**Scope:** move · **Needs:** OPEN,TACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add OPEN.


**Procedure / fires when:** Identify opponent opening move via predecessor replay and explicit engine/refutation proof; verify known trap signature or concrete trapping mechanism; actual m must realize refutation rather than unrelated gain. Requires opponent decision analysis for unsoundness.

**Stays silent on:** Sound book line, unrelated tactic, refutable trap.

**Lichess theme:** opening (context only), crushing (proxy).

**Negative control and how to falsify:** Sound defense in same opening should not trigger; verify trap refutation branch independently.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-10-10 — Repeated-piece movement

**Canonical FIRE:** Moves an already developed piece again during opening at avoidable cost while useful development is available.

**Canonical MUST NOT FIRE:** Forced retreat, gain of tempo, sound tactical maneuver or planned redeployment.

**Scope:** move · **Needs:** OPEN,H,ACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add OPEN, H, ACT.


**Procedure / fires when:** Track piece identity from initial position; in opening detect already developed piece moving again; prove sound development of another piece available and actual repeat loses useful tempo/safety through concrete mechanism.

**Stays silent on:** Forced retreat, attack with tempo, planned redeployment.

**Lichess theme:** none.

**Negative control and how to falsify:** Repeated knight move winning tempo with no loss must remain negative.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-10-11 — Premature queen development

**Canonical FIRE:** Queen enters play early and becomes exposed to avoidable tempo loss or tactical vulnerability that a sound alternative avoids.

**Canonical MUST NOT FIRE:** Sound theoretical queen move, useful check or queen move that cannot be exploited.

**Scope:** move · **Needs:** OPEN,TH,Q,H (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add OPEN, H.


**Procedure / fires when:** Find early queen departure while development pending; prove legal opponent harassment/attack yields meaningful tempo or material cost vs sound alternative; record concrete reply and loss mechanism.

**Stays silent on:** Theoretical queen move, safe check, harmless attack.

**Lichess theme:** none.

**Negative control and how to falsify:** Queen sortie with no viable harassment or better alternative must not fire.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-10-12 — Excessive pawn moves

**Canonical FIRE:** Unnecessary opening pawn moves repeatedly delay essential development or create meaningful weakness.

**Canonical MUST NOT FIRE:** Required pawn moves, sound center occupation, fianchetto setup or thematic breaks.

**Scope:** player · **Needs:** OPEN,H,ACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add OPEN, H, ACT.


**Procedure / fires when:** Collect opening pawn moves that causally delay useful development or weaken meaningful squares relative to sound alternatives; count repeated independent avoidable events per eligible opening pawn decision.

**Stays silent on:** Required central occupation, fianchetto, thematic break.

**Lichess theme:** none.

**Negative control and how to falsify:** Many sound pawn moves in known opening should yield zero harmful events.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-10-14 — Inappropriate castling

**Canonical FIRE:** Castling makes king materially more vulnerable or loses a necessary tempo compared with safe alternatives.

**Canonical MUST NOT FIRE:** Castling into an attack that can be adequately defended, inevitable danger or mere opposite-side castling.

**Scope:** move · **Needs:** TH,Q,H (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add H.


**Procedure / fires when:** If board.is_castling(m), compare king danger and required urgent tempo after castling vs legal alternatives; prove concrete attack or urgent loss caused by castling, not mere exposed appearance.

**Stays silent on:** Safe opposite-side castle, inevitable threat, defensible attack.

**Lichess theme:** castling (positive move context, not error label).

**Negative control and how to falsify:** Safe castle into apparent pressure must not fire; legal opponent refutation required.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-10-16 — Opening time waste

**Canonical FIRE:** Repeated disproportionate time use in demonstrated familiar or straightforward opening decisions with meaningful later clock cost.

**Canonical MUST NOT FIRE:** Unfamiliar deviations, complex theory, deliberate verification or missing clocks.

**Scope:** player · **Needs:** OPEN,CLOCK,DIFF,H (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add OPEN, CLOCK, DIFF, H.


**Procedure / fires when:** On previously demonstrated familiar low-difficulty independent opening choices, estimate personal/peer reference time at same time control and remaining clock; measure excess spend and later actual reserve deficit; report association not counterfactual cause unless budget accounting proves.

**Stays silent on:** Novel theory, complex decisions, missing clocks, deliberate verification.

**Lichess theme:** none.

**Negative control and how to falsify:** Inject equally long thinks only on novel difficult moves; opening waste must stay negative.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-10-17 — Opening-to-middlegame transition

**Canonical FIRE:** At the end of familiar opening play, finds or misses sound independent moves establishing a workable middlegame plan.

**Canonical MUST NOT FIRE:** Forced continuation, vague phase boundary, or attributing a later unrelated blunder to transition.

**Scope:** player · **Needs:** OPEN,PLAN,H,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add OPEN, PLAN, H.


**Procedure / fires when:** At verified repertoire exit, inspect first independent transition decisions; identify viable objective-action graph from structure; credit sound move advancing any viable plan, miss only with demonstrable concession and alternative.

**Stays silent on:** Forced continuation, vague boundary, unrelated later loss.

**Lichess theme:** none.

**Negative control and how to falsify:** Two different reviewed viable plans both pass; late unrelated blunder not attributed.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-10-18 — Opening advantage preservation

**Canonical FIRE:** After a meaningful opening advantage, subsequent independent moves preserve it or unnecessarily squander it within the defined transition window.

**Canonical MUST NOT FIRE:** Tiny fluctuating edge, forced tactical reversal, or advantage created only in late middlegame.

**Scope:** player · **Needs:** OPEN,H,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add OPEN, H.


**Procedure / fires when:** Establish stable meaningful edge at opening boundary, follow fixed independent-choice transition window; record preservation or attributable avoidable loss of edge with better candidate. Track opponent contributions separately.

**Stays silent on:** Tiny fluctuations, forced reversal, later-created edge.

**Lichess theme:** none.

**Negative control and how to falsify:** Change late middlegame result only; transition label invariant.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-10-19 — Opening disadvantage recovery

**Canonical FIRE:** Improves a genuine opening disadvantage through sound subsequent play while relevant recovery opportunities exist.

**Canonical MUST NOT FIRE:** Opponent gifts alone, tiny evaluation variation or position already equal.

**Scope:** player · **Needs:** OPEN,H,Q,OPP (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add OPEN, H, OPP.


**Procedure / fires when:** Start at verified opening disadvantage; identify subsequent sound recovery choices and actual edge change; require own resource materially contributes versus alternative, separately label opponent gifts.

**Stays silent on:** Opponent gift alone, tiny fluctuation, already equal.

**Lichess theme:** none.

**Negative control and how to falsify:** Replay gift after routine forced response; no player-created recovery credit.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-10-20 — White repertoire effectiveness

**Canonical FIRE:** Records opening quality and results from White's relevant repertoire positions under comparable context.

**Canonical MUST NOT FIRE:** Mixing Black games, tiny samples or attributing all game results to opening choice.

**Scope:** player · **Needs:** OPEN,H,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add OPEN, H.


**Procedure / fires when:** Apply 10-01 aggregation strictly to White, family and reached positions; report opening quality and results separately with intervals and exposure.

**Stays silent on:** Black games, small samples, raw outcome attribution.

**Lichess theme:** none.

**Negative control and how to falsify:** Flip color labels while keeping White cohort fixed; Black records must not alter White rate.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-10-21 — Black repertoire effectiveness

**Canonical FIRE:** Records opening quality and results for Black by opponent first-move family and defense actually reached.

**Canonical MUST NOT FIRE:** Mixing White games, ignoring opponent variation, or treating normal first-move disadvantage as weakness.

**Scope:** player · **Needs:** OPEN,H,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add OPEN, H.


**Procedure / fires when:** Apply 10-01 to Black, stratify by opponent first move and reached defense, compare color-specific baseline rather than zero evaluation.

**Stays silent on:** White games, normal first-move disadvantage, mixed defenses.

**Lichess theme:** none.

**Negative control and how to falsify:** Normal slight White edge in sound Black defense must not count as repertoire weakness.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-10-22 — Transposition recognition

**Canonical FIRE:** In an assessment or known repertoire, correctly handles the same relevant position reached through a different move order.

**Canonical MUST NOT FIRE:** Superficially similar structures with different rights, side to move or tactical details; PGN alone cannot prove recognition.

**Scope:** player · **Needs:** OPEN,H,AS (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add OPEN, H, AS.


**Procedure / fires when:** Canonicalize exact position including turn, rights, legal EP and history-sensitive state; identify different move orders reaching known node; grade independent sound response; direct recognition only in explicit task.

**Stays silent on:** Similar but different rights, unfamiliar node, inferred intent.

**Lichess theme:** none.

**Negative control and how to falsify:** Identical piece placement with different castling rights must not be merged.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-10-23 — Repertoire suitability

**Canonical FIRE:** Repeated evidence shows a repertoire leads to position types in which player performs well or poorly relative to alternatives, with coverage and learning goals considered.

**Canonical MUST NOT FIRE:** Small win-rate sample, generic style label or declaring a sound opening unsuitable solely due to rating.

**Scope:** player · **Needs:** OPEN,H,DIFF,AG (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add OPEN, H, DIFF, AG.


**Procedure / fires when:** Estimate each repertoire's distribution of reached structure/types, compare player skill on those types to viable repertoire alternatives with matched context and coverage; report supported suitability hypothesis, not causal counterfactual without comparative data.

**Stays silent on:** Generic style, sparse wins, rating alone.

**Lichess theme:** none.

**Negative control and how to falsify:** Equalize structure-specific skill across types; suitability warning should vanish even if raw opening win rates differ.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-10-24 — Repeated opening weakness

**Canonical FIRE:** Same opening position or functionally equivalent decision produces the same avoidable error across independent games.

**Canonical MUST NOT FIRE:** Different tactical positions with same ECO, duplicate transpositions in one game or deliberate sound experimentation.

**Scope:** player · **Needs:** OPEN,H,TACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add OPEN, H.


**Procedure / fires when:** Cluster independent reached positions by exact key or reviewed functional equivalence and verified causal error signature; count misses per eligible repeated opportunity, collapse transpositions within game.

**Stays silent on:** Same ECO only, duplicates, sound experimentation.

**Lichess theme:** none.

**Negative control and how to falsify:** Different tactical error in same opening must not merge; replay duplicate cannot create recurrence.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


## 11 · Middlegame positional skills


### CG-11-01 — Piece activity

**Canonical FIRE:** Chooses or misses a meaningful improvement in a piece's useful influence, with a sound alternative and no offsetting cost.

**Canonical MUST NOT FIRE:** Mobility count alone, unsafe activity or passive piece performing essential defense.

**Scope:** move · **Needs:** ACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add ACT.


**Procedure / fires when:** Compare piece-specific useful influence before and after each viable move; require meaningful new safe access, target pressure or useful defensive contribution without larger cost. Credit chosen improvement; miss only when the opportunity is lost and actual move is materially inferior.

**Stays silent on:** Raw mobility, unsafe activity, vital static defender.

**Lichess theme:** none.

**Negative control and how to falsify:** Increase pseudo-legal mobility into attacked squares; improvement must not fire.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-11-02 — Worst-piece improvement

**Canonical FIRE:** An identifiable least effective piece can be usefully activated and this improvement matters; player realizes or needlessly misses it.

**Canonical MUST NOT FIRE:** Activating a piece at tactical cost, forced urgent defense or several equally good plans treated as failures.

**Scope:** move · **Needs:** ACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add ACT.


**Procedure / fires when:** Rank own pieces by verified useful roles, not a scalar mobility count; require clearly ineffective piece with sound activation candidate that improves its role. Compare m against activation and equally valid priorities; negative only for avoidably inferior choice.

**Stays silent on:** Essential stationary defender, urgent defense, equally good other plan.

**Lichess theme:** none.

**Negative control and how to falsify:** Least mobile rook defending mate must not be labeled worst piece; review rank and alternative.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-11-03 — Piece coordination

**Canonical FIRE:** Moves create or lose concrete cooperation among pieces toward shared threats, defense or strategic objectives.

**Canonical MUST NOT FIRE:** Pieces merely adjacent/aligned or independent attacks with no meaningful interaction.

**Scope:** move · **Needs:** ACT,TH,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add ACT.


**Procedure / fires when:** Construct shared target/defense graph; detect newly complementary roles (support, line opening, mutual protection, coverage) whose joint action enables a useful threat or defense; compare actual loss of such interaction with viable alternative.

**Stays silent on:** Adjacency, redundant attackers, independent attacks.

**Lichess theme:** none.

**Negative control and how to falsify:** Remove one piece's claimed role in legal comparison; no change to mechanism refutes claimed cooperation.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-11-04 — Mobility awareness

**Canonical FIRE:** Recognizes useful movement options or avoids meaningful self-restriction when it affects position quality.

**Canonical MUST NOT FIRE:** Raw legal-move count, necessary blockade, or restricted piece with valuable task.

**Scope:** move · **Needs:** ACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add ACT.


**Procedure / fires when:** For relevant pieces compare safe useful destination/role sets under sound alternatives, including opponent replies. Credit avoiding self-restriction or improving meaningful options; miss only if lost useful options cause demonstrable concession.

**Stays silent on:** Raw legal count, necessary blockade, useful constrained defender.

**Lichess theme:** none.

**Negative control and how to falsify:** A blockade that reduces mobility but saves position must not count as restriction error.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-11-05 — Space advantage utilization

**Canonical FIRE:** Uses genuine controlled territory to improve pieces, restrict opponent or prepare a sound breakthrough.

**Canonical MUST NOT FIRE:** Advanced pawns without stable control, overextension or mere possession of space.

**Scope:** move · **Needs:** ACT,STRUCT,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add ACT.


**Procedure / fires when:** Identify stable territory controlled by pawn/piece network and safe entry squares; credit moves using that territory to improve pieces, restrict useful enemy options or prepare viable break; prove concrete benefit compared with alternatives.

**Stays silent on:** Advanced pawns alone, overextension, static space.

**Lichess theme:** none.

**Negative control and how to falsify:** Advanced unsupported pawn chain with exploitable holes must not establish space utilization.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-11-06 — Cramped-position handling

**Canonical FIRE:** When genuinely restricted, finds sound freeing exchanges, breaks or maneuvers; miss if a viable freeing resource is needlessly lost.

**Canonical MUST NOT FIRE:** Unavoidable cramped structure, unsound freeing sacrifice or space disadvantage alone.

**Scope:** move · **Needs:** ACT,STRUCT,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add ACT.


**Procedure / fires when:** Require cramped side with restricted useful piece destinations caused by structure/pressure, not tactical emergency alone; enumerate sound freeing trades, breaks, redeployments; grade actual move against resource set and opportunity loss.

**Stays silent on:** Unavoidable restriction, unsound release, space count alone.

**Lichess theme:** none.

**Negative control and how to falsify:** Same space deficit with no sound freeing move yields ineligible, not miss.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-11-09 — Semi-open-file control

**Canonical FIRE:** Uses a file without own pawn to pressure enemy pawn or entry squares meaningfully.

**Canonical MUST NOT FIRE:** File with own pawn blocking, irrelevant rook placement or unsafe occupation.

**Scope:** move · **Needs:** STRUCT,ACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add ACT.


**Procedure / fires when:** Use open_file_for and pawn_files to identify file with no own pawn and enemy pawn present; prove rook/queen pressure on that pawn or safe entry square is useful and sound. Credit actual use, miss only on avoidable meaningful loss of opportunity.

**Stays silent on:** Own pawn blocks, irrelevant rook, unsafe occupation.

**Lichess theme:** none.

**Negative control and how to falsify:** Insert own pawn in file or defend target adequately; no useful semi-open-file claim.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-11-11 — Bishop-pair utilization

**Canonical FIRE:** Retains or uses two bishops when their complementary long-range control is concretely advantageous, often in opening structure.

**Canonical MUST NOT FIRE:** Simply owning both bishops, unjustified refusal to exchange or blocked bishops without relevant potential.

**Scope:** move · **Needs:** ACT,STRUCT,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add ACT.


**Procedure / fires when:** When two bishops cover opposite colors, compare sound retaining/activating candidates to trade alternatives; require concrete complementary useful coverage or long-range access that changes prospects; record chosen retention/use only when mechanism matters.

**Stays silent on:** Merely owning bishops, justified trade, blocked pair with no benefit.

**Lichess theme:** none.

**Negative control and how to falsify:** Closed structure where sound knight trade improves prospects must not be penalized.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-11-12 — Good-bishop/bad-bishop awareness

**Canonical FIRE:** Recognizes and addresses meaningful restriction by own pawns on bishop's color complex, or exploits a more useful bishop.

**Canonical MUST NOT FIRE:** Color of pawns alone; active bad bishop outside chain, important defensive bishop or justified exchange.

**Scope:** move · **Needs:** ACT,STRUCT,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add ACT.


**Procedure / fires when:** Map own pawn restrictions on bishop's color and safe rays; identify genuinely constrained bishop with no essential compensating role, or superior enemy bishop target. Credit viable reroute, pawn break or exchange that addresses restriction.

**Stays silent on:** Pawn color count alone, active bishop outside chain, essential defense.

**Lichess theme:** none.

**Negative control and how to falsify:** Same-color pawns but bishop outside chain with active diagonal must not be called ineffective.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-11-13 — Knight-versus-bishop judgment

**Canonical FIRE:** Chooses a sound trade or placement based on actual structure, mobility and tasks of knight versus bishop.

**Canonical MUST NOT FIRE:** Generic bishop superiority, material count alone, or equivalent trade.

**Scope:** move · **Needs:** ACT,STRUCT,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add ACT.


**Procedure / fires when:** For relevant knight/bishop trade or placement compare each piece's safe access, stable outposts, pawn barriers, defensive tasks and resulting candidate quality; credit move only if those mechanism-specific differences support choice.

**Stays silent on:** Generic bishop superiority, equivalent trades, material count only.

**Lichess theme:** none.

**Negative control and how to falsify:** Reverse pawn structure from open to locked with corresponding role reversal; judgment cannot remain fixed to bishop.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-11-14 — Strong-piece exchange

**Canonical FIRE:** Avoids an unnecessary exchange of an effective piece when keeping it is demonstrably more valuable.

**Canonical MUST NOT FIRE:** Sound simplification, equal trade with improved structure or no viable alternative.

**Scope:** move · **Needs:** ACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add ACT.


**Procedure / fires when:** Identify effective piece with concrete useful role; compare exchange with viable keep-piece moves; fire preservation credit or harmful exchange only when resulting loss of role outweighs trade benefit under stable analysis.

**Stays silent on:** Sound simplification, improved structure, forced exchange.

**Lichess theme:** none.

**Negative control and how to falsify:** Trade strong bishop to win exact endgame; must not label unnecessary exchange.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-11-15 — Weak-piece exchange

**Canonical FIRE:** Exchanges an ineffective piece for useful enemy piece or structural benefit when sound opportunity exists.

**Canonical MUST NOT FIRE:** Trading weak piece at greater cost, losing necessary defender or mere nominal equality.

**Scope:** move · **Needs:** ACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add ACT.


**Procedure / fires when:** Identify own ineffective piece and viable exchange that removes useful enemy piece or gains structural benefit; evaluate post-exchange state and lost defensive duties. Credit if sound and attributable improvement, not just equal material.

**Stays silent on:** Vital defender, trade at greater cost, nominal equality.

**Lichess theme:** none.

**Negative control and how to falsify:** Weak-looking knight prevents mate; exchanging it must not qualify improvement.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-11-16 — Prophylaxis

**Canonical FIRE:** Prevents a plausible consequential opponent plan at reasonable cost while preserving own chances.

**Canonical MUST NOT FIRE:** Generic defensive move, imagined threat, or unnecessary passive move against harmless idea.

**Scope:** move · **Needs:** PLAN,TH,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add PLAN.


**Procedure / fires when:** Generate plausible opponent objective and legal setup/continuation after sound alternative; identify concrete enabling relation removed by m; verify prevention reduces meaningful future danger while preserving own prospects.

**Stays silent on:** Imaginary plan, generic defense, costly passive move.

**Lichess theme:** none.

**Negative control and how to falsify:** Same preventive move against opponent unable to execute plan must not receive prophylaxis credit.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-11-17 — Overprotection

**Canonical FIRE:** Adds useful support to an important strategic point beyond immediate minimum, enabling freedom or stability elsewhere.

**Canonical MUST NOT FIRE:** Redundant defenders with no benefit, wasted tempo or obligatory defense only.

**Scope:** move · **Needs:** ACT,PLAN,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add ACT, PLAN.


**Procedure / fires when:** Identify strategic point and minimum adequate defense against verified threats; require added support above minimum creates durable benefit such as freeing another defender or permitting sound maneuver. Verify role change through viable continuation.

**Stays silent on:** Redundancy with no benefit, compulsory defense, wasted tempo.

**Lichess theme:** none.

**Negative control and how to falsify:** Extra defender without any new freedom/stability should not fire; coach checks causal benefit.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-11-18 — Initiative preservation

**Canonical FIRE:** Maintains actionable forcing pressure or ability to dictate play when it offers meaningful benefit.

**Canonical MUST NOT FIRE:** Repeated checks without threat, attack no longer sound or correct transition to consolidation.

**Scope:** move · **Needs:** TH,ACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add ACT.


**Procedure / fires when:** Identify current actionable pressure constraining opponent useful replies; compare m to sound options preserving or converting pressure; credit preservation if meaningful benefit persists, miss only when avoidably lost without better conversion.

**Stays silent on:** Harmless checks, justified consolidation, refuted attack.

**Lichess theme:** none.

**Negative control and how to falsify:** Quiet move securing equivalent winning conversion must not be missed initiative.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-11-19 — Positional sacrifice

**Canonical FIRE:** Voluntary material investment obtains credible durable non-material compensation (activity, structure, king exposure, restriction).

**Canonical MUST NOT FIRE:** Forced loss, immediate forcing material regain alone, or speculative compensation without adequate evidence.

**Scope:** move · **Needs:** ACT,STRUCT,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add ACT.


**Procedure / fires when:** Track voluntary material investment using legal continuations and material ledger; rule out immediate forced material recovery as sole payoff; require sustained verified positional compensation with role/structure evidence and independent coach judgment on ambiguous cases.

**Stays silent on:** Forced loss, tactical regain only, speculative compensation.

**Lichess theme:** sacrifice (proxy only).

**Negative control and how to falsify:** Remove durable compensation mechanism while maintaining initial material loss; no positional-sacrifice credit.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-11-20 — Restriction

**Canonical FIRE:** Meaningfully limits useful enemy piece activity or freeing plans by a sound move.

**Canonical MUST NOT FIRE:** Legal-move count reduction alone, harmless containment or self-restriction of greater cost.

**Scope:** move · **Needs:** ACT,PLAN,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add ACT, PLAN.


**Procedure / fires when:** Identify useful opponent destinations or freeing objective before move; prove m soundly removes them through stable control or structural constraint, compare own opportunity cost.

**Stays silent on:** Raw move count reduction, harmless containment, greater self-restriction.

**Lichess theme:** none.

**Negative control and how to falsify:** Block an irrelevant move while leaving actual freeing break intact; restriction claim must fail.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-11-21 — Blockade

**Canonical FIRE:** Establishes stable effective restraint on a passed pawn or structural advance, often directly in front.

**Canonical MUST NOT FIRE:** Any piece before a pawn, easily removed blocker or pawn already harmless.

**Scope:** move · **Needs:** STRUCT,TH,Q (implicit BOARD for chess decisions).

**Feasibility:** Move-level procedure — verify proof/candidate providers.


**Procedure / fires when:** Use passed_pawns and forward to identify dangerous advance; find stable blocking square or equivalent restraint, verify opponent cannot cheaply remove restraint or bypass it; credit sound establishment or preservation of blockade.

**Stays silent on:** Harmless pawn, unstable blocker, piece merely ahead of pawn.

**Lichess theme:** none.

**Negative control and how to falsify:** Defender can capture blocker with tempo and promote; no stable blockade credit.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-11-22 — Color-complex exploitation

**Canonical FIRE:** Uses a cluster of meaningful weak squares of one color with appropriate pieces to create lasting pressure or entry.

**Canonical MUST NOT FIRE:** Single irrelevant square, bishop of matching color alone or squares adequately defensible.

**Scope:** move · **Needs:** STRUCT,ACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add ACT.


**Procedure / fires when:** Identify connected cluster of relevant same-color weak squares (pawn-chase resistance plus viable access); prove appropriate piece maneuver/pressure uses cluster and yields lasting entry or restriction. Require at least two meaningful squares, coach-calibrate cluster definition.

**Stays silent on:** Single irrelevant square, color match alone, adequately defended squares.

**Lichess theme:** none.

**Negative control and how to falsify:** Add effective pawn challenge or inaccessible entry; cluster exploitation must disappear.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-11-23 — Centralization

**Canonical FIRE:** Moves piece toward effective central influence when it improves practical activity and safety.

**Canonical MUST NOT FIRE:** Center coordinates alone, unsafe central square or justified flank assignment.

**Scope:** move · **Needs:** ACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add ACT.


**Procedure / fires when:** Measure move toward central influence via centre_control plus safe useful access/roles; require concrete activity gain without tactical or defensive concession. Compare to valid flank plans.

**Stays silent on:** Coordinates alone, unsafe center, vital flank duty.

**Lichess theme:** none.

**Negative control and how to falsify:** Move knight to central square where it is lost; centralization credit must not fire.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-11-24 — Strategic simplification

**Canonical FIRE:** Trades into a demonstrably favorable, more manageable position preserving important advantages.

**Canonical MUST NOT FIRE:** Trading automatically, giving up key advantage, forced exchange or reduction of material without strategic benefit.

**Scope:** move+player · **Needs:** Q,DIFF,TB,H (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add DIFF, TB, H.


**Procedure / fires when:** Trace voluntary trade sequence to stable resulting position; compare objectively preserved edge and human practical demands against sound nontrade alternatives; credit favorable manageable simplification with meaningful benefit. Use exact endgame outcome where supported.

**Stays silent on:** Forced trade, fewer pieces but greater practical difficulty, lost advantage.

**Lichess theme:** none.

**Negative control and how to falsify:** Trade into theoretical draw from won position; must not credit simplification.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-11-25 — Positional deterioration

**Canonical FIRE:** A sequence of independently avoidable strategic concessions cumulatively worsens position without one tactical cause explaining it.

**Canonical MUST NOT FIRE:** One blunder and forced aftermath, noise in evaluation, or necessary concessions in a lost position.

**Scope:** player · **Needs:** H,ACT,STRUCT,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add H, ACT.


**Procedure / fires when:** Identify sequence of independent strategic concessions with concrete role/structural mechanisms and stable quality losses; exclude one tactical cause and its forced aftermath. Aggregate cumulative deterioration within fixed episode window.

**Stays silent on:** Single blunder, noise, necessary concessions in lost position.

**Lichess theme:** none.

**Negative control and how to falsify:** Replace sequence with one tactical blunder plus forced moves; no positional deterioration episode.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


## 13 · Attack and defense


### CG-13-01 — Attack preparation

**Canonical FIRE:** Improves necessary piece support, lines or king-target access before a sound attack becomes available.

**Canonical MUST NOT FIRE:** Generic development unrelated to attack, delay missing urgent tactic or decorative piece moves.

**Scope:** move+player · **Needs:** TH,ACT,PLAN,Q,H (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add ACT, PLAN, H.


**Procedure / fires when:** Identify specific later sound attack and necessary support/line/access that was absent before preparatory move; verify move creates it and attack is sound under relevant defenses, without missing urgent tactic. Link preparation event to objective; no intent claim.

**Stays silent on:** Generic development, unrelated later attack, missed immediate win.

**Lichess theme:** none.

**Negative control and how to falsify:** Same preparatory move with different unrelated attack later must not be credited.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-13-02 — Attack timing

**Canonical FIRE:** Starts or continues attack at a moment when its concrete threats work and delay/haste matters.

**Canonical MUST NOT FIRE:** Attack merely present, forced check, or judging solely by final game result.

**Scope:** move · **Needs:** TH,TACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Move-level procedure — verify proof/candidate providers.


**Procedure / fires when:** Compare immediate attack candidate with viable preparation/delay candidates; prove concrete attack payoff now and either delay loses opportunity or premature launch refuted; grade actual choice by timing consequence.

**Stays silent on:** Attack merely present, forced check, result-only assessment.

**Lichess theme:** none.

**Negative control and how to falsify:** Both now and delayed routes preserve equivalent payoff; no timing fault.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-13-03 — Attacking-piece coordination

**Canonical FIRE:** Multiple pieces contribute essential complementary threats, control or support in a sound attack.

**Canonical MUST NOT FIRE:** Pieces near king without actionable cooperation or a solo tactic.

**Scope:** move · **Needs:** TH,ACT,TACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add ACT.


**Procedure / fires when:** Build attack proof graph linking each participating piece to necessary complementary role (checks, flight control, support, line opening); require at least two meaningful roles and sound attack.

**Stays silent on:** Proximity, redundant pieces, solo tactic.

**Lichess theme:** none.

**Negative control and how to falsify:** Remove claimed extra piece's contribution in legal control; same payoff means role not necessary.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-13-04 — King exposure exploitation

**Canonical FIRE:** Uses genuine weakness in enemy king safety through a sound concrete attack or material/mating gain.

**Canonical MUST NOT FIRE:** Exposed-looking king that is safe, irrelevant check or unsound sacrifice.

**Scope:** move · **Needs:** TH,TACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Move-level procedure — verify proof/candidate providers.


**Procedure / fires when:** Identify actual king weakness (open approach, undefendable flight/entry square, missing shield) and verify sound attack exploits that exact weakness to material/mating gain. Use king_zone and opens_line_to_king as candidates.

**Stays silent on:** Exposed-looking safe king, unrelated check, unsound attack.

**Lichess theme:** exposedKing (proxy).

**Negative control and how to falsify:** Restore adequate defense while retaining exposed shape; no exploitation proof.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-13-08 — Attack continuation

**Canonical FIRE:** After establishing a viable attack, selects a move preserving its meaningful threat or payoff.

**Canonical MUST NOT FIRE:** Switching to a stronger conversion, attack already neutralized or forced response.

**Scope:** move+player · **Needs:** TH,TACT,H,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add H.


**Procedure / fires when:** Track established sound attack objective; after opponent response recompute its viability; grade next independent move for preserving payoff or stronger conversion; miss only if m avoidably loses viable attack.

**Stays silent on:** Already neutralized attack, stronger conversion, forced reply.

**Lichess theme:** none.

**Negative control and how to falsify:** Opponent eliminates all sound attacking options; no continuation miss.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-13-09 — Switching attack wings

**Canonical FIRE:** Transfers pressure to opposite wing when new weakness or defensive concentration makes it beneficial.

**Canonical MUST NOT FIRE:** Random change of target, abandoning decisive attack or forced relocation.

**Scope:** player · **Needs:** TH,PLAN,H,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add PLAN, H.


**Procedure / fires when:** Track meaningful pressure objective on one wing, compare changed defensive distribution/new weakness on opposite wing; require sound transfer that creates exploitable pressure while original attack no longer best/necessary.

**Stays silent on:** Random switch, abandoning decisive attack, forced relocation.

**Lichess theme:** none.

**Negative control and how to falsify:** Switch wing while original mate available and new attack unsound; no positive credit.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-13-10 — Initiative maintenance

**Canonical FIRE:** Keeps concrete pressure or tempo advantage through sound moves when beneficial.

**Canonical MUST NOT FIRE:** Harmless checks, unnecessary aggression or correct decision to consolidate.

**Scope:** move · **Needs:** TH,ACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add ACT.


**Procedure / fires when:** Reuse 11-18 proof of actionable pressure and constrained useful replies, specifically in attack episode; preserve benefit or convert soundly; shared witness, not independent corroboration.

**Stays silent on:** Harmless checks, correct consolidation.

**Lichess theme:** none.

**Negative control and how to falsify:** Repeated checks permitting escape with no benefit must not earn initiative.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-13-11 — Attacking with insufficient pieces

**Canonical FIRE:** Launches a refutable attack because necessary supporting resources are unavailable and sound preparation exists.

**Canonical MUST NOT FIRE:** Sound attack by few pieces, tactical mating combination or mere low attacker count.

**Scope:** move · **Needs:** TH,TACT,PLAN,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add PLAN.


**Procedure / fires when:** Identify attempted attack with legal refutation due to missing specific supporting role (defender removal, entry control, reinforcement); prove sound preparation alternative exists and would resolve missing role in viable attack plan. If only low attacker count, abstain.

**Stays silent on:** Sound few-piece attack, genuine mating combination, refutation unrelated to support.

**Lichess theme:** none.

**Negative control and how to falsify:** Two-piece forced mate must never count insufficient attack resources.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-13-12 — Overextension

**Canonical FIRE:** Pushes pieces/pawns beyond sustainable support, creating exploitable weaknesses or counterplay avoidably.

**Canonical MUST NOT FIRE:** Sound space gain, justified sacrifice or mere advanced piece position.

**Scope:** move · **Needs:** STRUCT,ACT,TH,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add ACT.


**Procedure / fires when:** Detect advanced pawn/piece whose support or retreat becomes inadequate and creates specific exploitable hole, target or counterplay; verify actual cost vs safe alternative.

**Stays silent on:** Sound space gain, justified sacrifice, advanced but supported piece.

**Lichess theme:** none.

**Negative control and how to falsify:** Same advanced pawn supported with no actionable weakness must be negative.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-13-13 — Missed breakthrough

**Canonical FIRE:** A concrete sound way to penetrate a defensive structure or open decisive lines is available but needlessly forgone.

**Canonical MUST NOT FIRE:** Speculative break, equivalent winning route or a line relying on opponent error.

**Scope:** move · **Needs:** TH,TACT,STRUCT,Q (implicit BOARD for chess decisions).

**Feasibility:** Move-level procedure — verify proof/candidate providers.


**Procedure / fires when:** Enumerate legal breaks/penetrating moves opening decisive line or target through existing defense; prove sound payoff against relevant defenses and miss only if actual move loses it without equivalent route.

**Stays silent on:** Speculative break, equal winning route, cooperation required.

**Lichess theme:** clearance (proxy).

**Negative control and how to falsify:** Add defender that refutes candidate breakthrough; opportunity must disappear.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-13-14 — Attack-to-endgame transition

**Canonical FIRE:** Uses attack to enter a favorable endgame when that secures advantage, or misses such conversion opportunity.

**Canonical MUST NOT FIRE:** Forced trade, lost attack with no favorable option or choosing another reliable win.

**Scope:** move+player · **Needs:** TH,H,Q,TB (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add H, TB.


**Procedure / fires when:** From established attack identify voluntary exchange sequence into verified favorable ending; compare attack continuation and transition; credit chosen sound transition, miss only if actual choice sacrifices advantage despite reliable transition.

**Stays silent on:** Forced trade, lost attack with no good ending, alternate reliable win.

**Lichess theme:** none.

**Negative control and how to falsify:** Trade into drawn ending while attack yields forced win; no positive credit.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-13-15 — Failed mating attack

**Canonical FIRE:** Commits to an identifiable mating attack that is refuted or needlessly loses its payoff through a player choice.

**Canonical MUST NOT FIRE:** Sound attack converted to material, speculative pressure never claiming mate or opponent strong defense to an objectively sound move.

**Scope:** player · **Needs:** MATE,TH,H,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add H.


**Procedure / fires when:** Track identifiable mating attack via proven mate threat or explicit submitted goal with concrete mechanism; detect refutation of unsound start or later discretionary loss of verified mating payoff; separately record sound material conversion.

**Stays silent on:** Speculative pressure without mating claim, opponent sound defense to sound move, stronger conversion.

**Lichess theme:** none.

**Negative control and how to falsify:** Same attack wins material soundly instead of mating; no failed-mate label unless objective actually lost avoidably.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-13-17 — Defensive move recognition

**Canonical FIRE:** Finds a meaningful legal defense that prevents a concrete loss or reduces unavoidable harm.

**Canonical MUST NOT FIRE:** Any passive move, forced only legal move as diagnostic mastery or defense against nonexistent threat.

**Scope:** move · **Needs:** TH,Q (implicit BOARD for chess decisions).

**Feasibility:** Move-level procedure — verify proof/candidate providers.


**Procedure / fires when:** Require concrete loss/pressure and at least one meaningful legal defense; compare all sound/minimum-harm responses to actual m. Credit nonforced adequate defense; miss if preventable loss remains.

**Stays silent on:** Forced only legal move, nonexistent threat, passive move alone.

**Lichess theme:** defensiveMove.

**Negative control and how to falsify:** Non-obvious saving move outside top PV must be credited; only legal move ineligible as mastery.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-13-18 — Defensive resource recognition

**Canonical FIRE:** Finds an active or non-obvious defensive mechanism that preserves chances in a genuinely difficult position.

**Canonical MUST NOT FIRE:** Routine obvious recapture, resource depending on weak reply or hopeless position.

**Scope:** move+player · **Needs:** TH,TACT,DIFF,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add DIFF.


**Procedure / fires when:** Require objectively difficult inferior/under-pressure position and independently established low-obviousness resource (active or surprising) that preserves prospects; prove against relevant defenses, credit actual choice.

**Stays silent on:** Routine recapture, cooperation-only resource, no viable resistance.

**Lichess theme:** defensiveMove (proxy), quietMove (proxy).

**Negative control and how to falsify:** Ordinary recapture with same eval gain must not earn difficult resource credit.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-13-20 — Defensive piece coordination

**Canonical FIRE:** Pieces jointly perform necessary defensive tasks without preventable overload or loss of activity.

**Canonical MUST NOT FIRE:** Many defenders near king but ineffective, redundant defense or no threat.

**Scope:** move · **Needs:** TH,ACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add ACT.


**Procedure / fires when:** Construct threat-defense assignments; require two or more pieces contributing necessary complementary defense without avoidable overload, with sound continuation; detect harmful loss of coordination only with concrete threat witness.

**Stays silent on:** Many nearby defenders, redundant cover, absent threat.

**Lichess theme:** none.

**Negative control and how to falsify:** Two defenders covering same harmless square must not qualify.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-13-21 — Closing dangerous lines

**Canonical FIRE:** Soundly blocks or closes an actionable attacking line to reduce meaningful danger.

**Canonical MUST NOT FIRE:** Blocking harmless ray, self-pinning at greater cost or an unrelated pawn move.

**Scope:** move · **Needs:** TH,TACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Move-level procedure — verify proof/candidate providers.


**Procedure / fires when:** Identify actionable slider ray or prospective entry line, compare before/after blockers and concrete threat; m soundly closes it and prevents significant consequence. Use blockers_between and opens_line_to_king to nominate.

**Stays silent on:** Harmless ray, costly self-pin, unrelated move.

**Lichess theme:** interference (different mechanism, proxy only).

**Negative control and how to falsify:** Blocked line that never threatens anything must not fire.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-13-22 — Sacrifice refutation

**Canonical FIRE:** Finds a sound response disproving an opponent's voluntary unsound sacrifice.

**Canonical MUST NOT FIRE:** Accepting a sound sacrifice and surviving only by luck, declining when equivalent, or forced material gain unrelated to refutation.

**Scope:** move · **Needs:** TACT,Q,OPP,H (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add OPP, H.


**Procedure / fires when:** Replay opponent offer; verify voluntary unsound sacrifice against best defense (not just material count), identify refuting continuation or equivalent response; grade actual response with mechanism and soundness.

**Stays silent on:** Sound sacrifice, luck, unrelated forced gain.

**Lichess theme:** defensiveMove (proxy).

**Negative control and how to falsify:** Sound sacrifice with attractive acceptance but forced loss must not be labeled refuted.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-13-23 — Attack neutralization

**Canonical FIRE:** Eliminates or sufficiently reduces a genuine sustained attack while preserving viable position.

**Canonical MUST NOT FIRE:** Single check answered with threats remaining, attacker voluntarily abandons attack, or costly defense when better exists.

**Scope:** player · **Needs:** TH,H,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add H.


**Procedure / fires when:** Track sustained attack as connected actionable threats across successive decisions; require defensive action removes/reduces all consequential residual threats and preserves viable prospects; distinguish attacker voluntary withdrawal from defender-created neutralization.

**Stays silent on:** Only one check answered, residual threat, attacker abandons without defensive cause.

**Lichess theme:** none.

**Negative control and how to falsify:** One blocked check followed by still-forced mate must not close episode as neutralized.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-13-24 — Defensive flexibility

**Canonical FIRE:** Changes defensive approach appropriately when threats or resources change.

**Canonical MUST NOT FIRE:** Unnecessary switching, forced moves or sticking with still valid defense.

**Scope:** player · **Needs:** TH,PLAN,H,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add PLAN, H.


**Procedure / fires when:** Track defensive objective and sound response set; when new threat or changed resources make old defense inadequate, identify viable changed approach and credit if adopted; miss only if continuing old defense is avoidably harmful.

**Stays silent on:** Forced move, random switches, valid continued defense.

**Lichess theme:** none.

**Negative control and how to falsify:** Same threat remains adequately handled by old approach; no demand to switch.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-13-25 — Counterattack recognition

**Canonical FIRE:** Chooses or identifies sound counterplay that addresses or outweighs an actual threat.

**Canonical MUST NOT FIRE:** Irrelevant attack, unsafe counter-threat or position without meaningful pressure.

**Scope:** move · **Needs:** TH,TACT,ACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add ACT.


**Procedure / fires when:** Require actual pressure and sound active counter-threat that neutralizes or outweighs it after relevant replies; compare to defensive alternatives and record threat mechanism.

**Stays silent on:** Irrelevant counterattack, unsafe move, no pressure.

**Lichess theme:** defensiveMove (proxy).

**Negative control and how to falsify:** Keep counterplay but remove original threat; no counterattack-response label.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-13-26 — Unnecessary passive defense

**Canonical FIRE:** Chooses inferior passive defense where a sound active response or counterplay materially improves prospects.

**Canonical MUST NOT FIRE:** Sound consolidation, forced defense or marginal alternative.

**Scope:** move · **Needs:** TH,ACT,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add ACT.


**Procedure / fires when:** Identify real pressure and candidate active sound defense; classify actual defensive move as inferior and materially more passive with specific lost activity/counterplay; require no compensating benefit.

**Stays silent on:** Sound consolidation, forced defense, marginal difference.

**Lichess theme:** none.

**Negative control and how to falsify:** Quiet defense equal to active move and simpler must not be a fault.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-13-27 — Overdefending nonexistent threats

**Canonical FIRE:** Repeatedly spends moves or resources addressing threats that have no credible harmful continuation, incurring avoidable cost.

**Canonical MUST NOT FIRE:** Useful prophylaxis, real future danger or defensive move with independent benefit.

**Scope:** player · **Needs:** TH,PLAN,H,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add PLAN, H.


**Procedure / fires when:** Detect moves specifically adding defense to a candidate threat/target; require verified absence of credible harm across relevant plausible continuations plus inferior choice and no useful independent role; aggregate recurring eligible costly defenses. If intention unobserved describe move effect only.

**Stays silent on:** Useful prophylaxis, genuine future danger, independent benefit.

**Lichess theme:** none.

**Negative control and how to falsify:** Threat not immediate but credible two-move plan must not count imaginary.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-13-28 — Emergency defense

**Canonical FIRE:** Finds a precise resource when facing imminent substantial loss or mate and limited viable answers remain.

**Canonical MUST NOT FIRE:** Ordinary defense, forced hopeless move or no imminent threat.

**Scope:** move · **Needs:** TH,MATE,Q (implicit BOARD for chess decisions).

**Feasibility:** Move-level procedure — verify proof/candidate providers.


**Procedure / fires when:** Prove imminent substantial loss or forced mate, enumerate viable legal saving/minimum-harm responses; require limited nontrivial choices and concrete precise resource. Credit actual saving move; miss when avoidable consequence allowed.

**Stays silent on:** Ordinary defense, hopeless forced move, no imminent danger.

**Lichess theme:** defensiveMove (proxy).

**Negative control and how to falsify:** Add several ordinary viable defenses or remove imminent threat; emergency classification must change.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-13-29 — Transition into a defensible endgame

**Canonical FIRE:** Chooses a sound exchange/transition that removes attacking danger and retains a viable ending.

**Canonical MUST NOT FIRE:** Trading into a lost ending unnecessarily, forced transition or ending already defensible without it.

**Scope:** move+player · **Needs:** TH,H,Q,TB (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add H, TB.


**Procedure / fires when:** Verify existing sustained attack and voluntary trade/transition removes attacking resources; adjudicate ending viability against relevant best play, compare alternatives. Credit choice if it preserves best attainable board outcome or practical chances with evidence.

**Stays silent on:** Forced trade, lost ending with saving alternative, already no danger.

**Lichess theme:** none.

**Negative control and how to falsify:** Exact tablebase loss after trade when drawing alternative exists; no defensible-ending credit.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-13-30 — Fortress recognition

**Canonical FIRE:** Recognizes a stable defensive arrangement that superior material cannot break under credible best play and preserves it.

**Canonical MUST NOT FIRE:** Temporary blockade, unproven draw based on shallow evaluation, or fortress broken by legal maneuver.

**Scope:** move+player · **Needs:** TB,TH,H,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add TB, H.


**Procedure / fires when:** Only prove fortress where exact supported outcome or reviewed exhaustive invariant establishes unbreakable defense and opponent cannot force progress, despite material edge; identify maintaining moves and verify m preserves arrangement. Outside proof domain report candidate/abstain, not exact draw.

**Stays silent on:** Shallow flat eval, temporary blockade, legal breakthrough.

**Lichess theme:** none.

**Negative control and how to falsify:** Known breakable fortress lookalike or exact win must refute; tablebase draw alone does not prove fortress mechanism.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


## 20 · Mistake signatures


### CG-20-05 — Missed forced win

**Canonical FIRE:** A verified winning continuation is available and player's move unnecessarily relinquishes win or meaningful decisive advantage.

**Canonical MUST NOT FIRE:** Unstable analysis, alternate reliable win, line depending on cooperation or deep mate shortcut missed while still winning.

**Scope:** move · **Needs:** Q,MATE,TB (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add TB.


**Procedure / fires when:** Prove winning continuation using forced mate/exact WDL or explicitly distinguished stable decisive advantage; grade m that relinquishes established win/edge while viable alternative preserves it. Separate exact vs estimated evidence.

**Stays silent on:** Alternate win, shallow unstable evaluation, deep-mate shortcut missed.

**Lichess theme:** mate/advantage/crushing (candidate positives).

**Negative control and how to falsify:** Longer winning mate or tablebase win after m must not be flagged loss of win.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-20-06 — Allowed forced loss

**Canonical FIRE:** Choice gives opponent a verifiable decisive continuation when a viable alternative avoided it.

**Canonical MUST NOT FIRE:** Position already forced lost, speculative refutation or counting forced follow-ups again.

**Scope:** move · **Needs:** Q,MATE,TB (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add TB.


**Procedure / fires when:** Prove position before m has viable nonlosing or materially better outcome; after m verify opponent decisive continuation and its attribution to m. Fire once at creating move; deduplicate forced follow-ups.

**Stays silent on:** Already lost, speculative line, forced aftermath.

**Lichess theme:** none.

**Negative control and how to falsify:** Exact already-lost position or sole legal response must not produce new allowed-loss event.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-20-11 — Repeated small inaccuracies

**Canonical FIRE:** Multiple independent avoidable modest errors cause cumulative meaningful deterioration within a defined episode.

**Canonical MUST NOT FIRE:** Noise, forced aftermath of a single blunder or negligible equivalent choices.

**Scope:** player · **Needs:** H,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add H.


**Procedure / fires when:** Within predeclared window count distinct modest independently avoidable meaningful quality losses, excluding engine noise and major tactical episode; require cumulative stable degradation attributable to own choices. Proposed 3+ events over 8 independent choices, calibrate.

**Stays silent on:** One blunder/forced aftermath, cosmetic losses.

**Lichess theme:** none.

**Negative control and how to falsify:** One large loss split into repeated row tags must not create small-error episode.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-20-12 — First-blunder timing

**Canonical FIRE:** Records earliest qualifying independent major error by player in a game, including phase and move.

**Canonical MUST NOT FIRE:** Forced loss classified as new blunder, no qualifying error or incomplete game prefix.

**Scope:** player · **Needs:** H,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add H.


**Procedure / fires when:** Order complete game own decisions by ply, select first independently verified qualifying major avoidable error and return move/phase; if prefix missing report earliest observed only, not first.

**Stays silent on:** No error, forced moves, incomplete prefix misrepresented.

**Lichess theme:** none.

**Negative control and how to falsify:** Shuffle storage order or remove first segment; first-error claim must remain correct or abstain.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-20-13 — Last-decisive-mistake timing

**Canonical FIRE:** Records last independent avoidable mistake that materially changes final recoverable board outcome, where supported.

**Canonical MUST NOT FIRE:** Last bad-looking move in already lost position, clock-only result or causal certainty where multiple alternatives unclear.

**Scope:** player · **Needs:** H,Q,TB,OPP (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add H, TB, OPP.


**Procedure / fires when:** Track verified board outcome bands and recoveries through complete game; select last own avoidable choice crossing decisive outcome boundary that is not restored before termination; verify better option and exclude clock-only end. Label last observed decisive transition rather than sole cause.

**Stays silent on:** Already lost, later cosmetic error, timeout, unclear attribution.

**Lichess theme:** none.

**Negative control and how to falsify:** Player blunders, opponent restores draw, player blunders again: only second transition eligible as last.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-20-14 — Consecutive mistake cluster

**Canonical FIRE:** Several independent meaningful avoidable errors occur over nearby player decisions while alternatives remain.

**Canonical MUST NOT FIRE:** Multiple tags on same move, forced replies or one tactic counted as cluster.

**Scope:** player · **Needs:** H,Q (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add H.


**Procedure / fires when:** Create chronological sequence of independent avoidable errors and cluster in fixed rolling decision window (initial 3 in 5 discretionary choices, calibrate). Deduplicate episodes; retain count and opportunities.

**Stays silent on:** Multiple tags per move, forced replies, single combination.

**Lichess theme:** none.

**Negative control and how to falsify:** Repeated copies of same error event cannot satisfy cluster.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-20-15 — Recurring mistake signature

**Canonical FIRE:** Same causal chess mechanism appears in independent errors across different eligible positions/games.

**Canonical MUST NOT FIRE:** Same centipawn loss but different mechanism, duplicate game, or correlated tags treated as independent recurrence.

**Scope:** player · **Needs:** H,TACT (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add H.


**Procedure / fires when:** Group independently verified errors by causal mechanism fingerprint across distinct games/positions; count eligible occurrences and errors; require repeated evidence beyond sampling uncertainty.

**Stays silent on:** Same cp_loss, duplicate game, correlated labels.

**Lichess theme:** none.

**Negative control and how to falsify:** Shuffle mechanisms while preserving eval losses; signature should disappear.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-20-16 — Unpunished mistake

**Canonical FIRE:** Player makes a genuine avoidable error and opponent fails to exploit its specific available refutation at next meaningful chance.

**Canonical MUST NOT FIRE:** Sound move, impossible refutation or opponent chooses equally strong alternative exploitation.

**Scope:** move+player · **Needs:** H,Q,OPP (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add H, OPP.


**Procedure / fires when:** Verify own mistake and specific refutation available on next meaningful opponent turn; analyse actual opponent move against refutation alternatives from opponent perspective; fire unpunished only if opponent forfeits that payoff, including equal alternative exploitation as punished.

**Stays silent on:** No actual opponent move, no refutation, equivalent punishment.

**Lichess theme:** none.

**Negative control and how to falsify:** Opponent chooses different equally strong punishment: must not call unpunished.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-20-17 — Lucky-win dependency

**Canonical FIRE:** Across wins, repeated reliance on opponents failing to exploit serious avoidable errors, compared with matched game context.

**Canonical MUST NOT FIRE:** Any comeback win, ordinary human imperfections, opponent deliberate practical choice or implying luck as sole cause.

**Scope:** player · **Needs:** H,Q,OPP,AG (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add H, OPP, AG.


**Procedure / fires when:** Across completed wins count independent serious errors left unpunished (20-16) and whether game recovered through these missed punishments; compare matched wins by rating/time/difficulty and opportunity, report reliance association not luck causality.

**Stays silent on:** Ordinary minor errors, sound practical risks, comeback due to own resource alone.

**Lichess theme:** none.

**Negative control and how to falsify:** Wins with same errors all punished but later earned recovery must not raise missed-punishment rate.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-20-19 — High-difficulty error

**Canonical FIRE:** Avoidable error in a decision independently shown to require difficult calculation/judgment relative to declared player/context standard.

**Canonical MUST NOT FIRE:** Large evaluation loss alone, easy hanging piece, or complexity asserted without evidence.

**Scope:** move · **Needs:** Q,DIFF (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add DIFF.


**Procedure / fires when:** Require independently calibrated pre-move difficulty above declared reference band and actual meaningful avoidable error with viable alternative; emit high-difficulty error distinct from generic blunder.

**Stays silent on:** Large cp_loss as difficulty, simple hanging piece, missing calibration.

**Lichess theme:** none.

**Negative control and how to falsify:** Hold pre-move position fixed and swap played moves; difficulty must remain invariant.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.


### CG-20-20 — Familiar-pattern mistake

**Canonical FIRE:** Misses a meaningful motif previously encountered or studied in functionally equivalent eligible circumstances.

**Canonical MUST NOT FIRE:** Different mechanism with same tag, no prior exposure evidence or substantially harder variant.

**Scope:** player · **Needs:** H,AS,TACT,DIFF (implicit BOARD for chess decisions).

**Feasibility:** Conditional — verify/add H, AS, DIFF.


**Procedure / fires when:** Require dated prior encounter/study with same proven mechanism in functionally equivalent opportunity; compare variant difficulty and independent current miss; emit familiar-pattern error, not forgetting unless delayed assessment supports it.

**Stays silent on:** Same broad tag different mechanism, no exposure, much harder variation.

**Lichess theme:** none.

**Negative control and how to falsify:** Replace prior motif by superficially similar different mechanism; familiarity claim must disappear.


**Validation:** Apply row-specific control above and shared §9; use an independent appropriate reference for this outcome. Missing prerequisites or uncertain evidence => ABSTAIN/MISSING_DATA, not success or failure.
