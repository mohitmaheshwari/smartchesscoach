# 308 waived detectors — individual build and diagnostic specifications

Source snapshot: 215 registered / 308 waived; proposals, not tested algorithms. Group A/B retain earlier algorithms/definitions, and each now has a specific active task or real-evidence route. The 126 outside-brief rows have individually authored routes, eligibility and falsifiers. No game claim is replaced by task performance. Read the master prompt for common denominator, missing-data, validation and release rules.

## Part I — 182 algorithm/definition rows

## Group A

### CG-05-01 — Tunnel-vision pattern

**Canonical FIRE:** While pursuing a locally identifiable threat or plan, repeatedly misses unrelated salient threats elsewhere despite a viable response.

**Canonical MUST NOT FIRE:** Any blunder during an attack, forced concessions or unknown attention direction; do not claim gaze or thoughts.

**Build / operational definition (player; dependencies TH,ACT,H):** Collect missed-threat events from 05-02; require a concurrent identifiable own objective in a disjoint region, unrelated to the threat; compare misses on eligible remote vs local threats while pursuing objectives, matched by difficulty and clock. Fire only on repeated excess remote misses across games.

**Active diagnostic or data route:** Uncued mixed attack/defense boards with attractive local attack and remote threat; vary threat region and match difficulty. Record actual move, then optional threat-square tap; compare remote versus local miss rates.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Attack where threat is answered by counterplay; forced loss; objective not identifiable.

**Independent validation lead:** none. Matched actor with same overall error rate but no remote concentration must stay negative; audit region and objective assignments.

### CG-05-02 — Opponent-threat neglect

**Canonical FIRE:** A concrete opponent threat existed before the move, could reasonably be addressed, and the chosen move fails to address it or create sufficient counter-threat.

**Canonical MUST NOT FIRE:** Harmless attacks, unavoidable threats, sound counterplay, or threats first created after the move.

**Build / operational definition (move; dependencies TH,Q):** Enumerate concrete opposing threats existing at B using legal threat hypotheses and prove their payoff if ignored; find sound legal responses; test actual m for survival of the same mechanism or sufficient counter-threat. Fire neglect only if a preventable threat remains actionable and meaningful loss follows under verified reply.

**Active diagnostic or data route:** Mixed boards with a genuine preventable threat, harmless threat, and viable counterplay. Play independently before threat identification; grade by the same threat witness.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Threat created by m, no viable defense, harmless attack, sound counterplay.

**Independent validation lead:** defensiveMove (candidate positives only). A matched position with the same geometry but adequate counterplay must not fire; verify threat witness and saving move independently.

### CG-05-10 — Last-move awareness

**Canonical FIRE:** Fails to address a meaningful new threat or opportunity specifically created by the opponent's immediately preceding move.

**Canonical MUST NOT FIRE:** Threat already present and unchanged, harmless last move or an unavoidable consequence.

**Build / operational definition (move; dependencies TH,H,Q):** Replay previous opponent move from actual predecessor; compare threat/available-gain mechanism IDs before and after; require new or materially strengthened actionable mechanism and sound response; fire if m neglects that mechanism with attributable cost.

**Active diagnostic or data route:** Show actual previous move with no hint; choose response and optionally identify what changed. Include unchanged threats and harmless last moves.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Old unchanged threat, forced loss, harmless new attack.

**Independent validation lead:** none. Move a different piece with no change to threat graph; firing would refute novelty test.

### CG-05-14 — Repeated oversight

**Canonical FIRE:** The same concrete overlooked mechanism recurs across independent eligible positions after accounting for shared tactical sequences.

**Canonical MUST NOT FIRE:** Duplicate tags on one combination, generic repeated losses, or unrelated mistakes with same evaluation loss.

**Build / operational definition (player; dependencies H,TH):** Group verified oversight events by mechanism fingerprint (motif, threatened asset, missed defensive relation), collapse shared combinations and duplicate games; compare repeated misses to independent eligible occurrences; report counts and rate with uncertainty.

**Active diagnostic or data route:** Use novel spaced variants of the same independently proved mechanism mixed with other mechanisms. Track game recurrence separately and deduplicate one combination.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Same cp_loss, unrelated mechanisms, multiple tags on one combination.

**Independent validation lead:** none. Duplicate one game 20 times or shuffle mechanism IDs; recurring finding must not arise from duplication or generic errors.

### CG-07-01 — Piece movement knowledge

**Canonical FIRE:** In explicit rule tasks, demonstrates or fails to demonstrate legal movement of a named piece under relevant constraints.

**Canonical MUST NOT FIRE:** Legal PGN moves alone prove mastery; illegal attempts blocked by UI and not recorded; mistakes caused by misunderstanding task.

**Build / operational definition (player; dependencies AS):** Present rule task with named piece and board; record attempted destination before legality filtering, grade against exact legal moves under stated constraints; separate pure movement from check/pin constraints. Emit demonstrated or failed on completed first attempts, aggregate by piece and constraint.

**Active diagnostic or data route:** Select all legal destinations for a named piece on boards with blocking, checks, pins and special constraints; capture invalid taps in assessment only without permitting illegal game moves.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Legal PGN play, discarded illegal attempts, ambiguous prompt.

**Independent validation lead:** none. Actor submits illegal moves hidden by UI: telemetry must retain them; exact legal move oracle must agree.

### CG-07-04 — Check awareness

**Canonical FIRE:** Recognizes check and correctly identifies legal resolutions in an assessment or recorded relevant decision.

**Canonical MUST NOT FIRE:** Legal play enforced by the board alone; failure to find best legal response is not necessarily rule ignorance.

**Build / operational definition (player; dependencies AS):** Present positions both in and out of check; ask check status and legal resolution(s); grade check via board.is_check and resolution via legal move enumeration, independently of best-move evaluation.

**Active diagnostic or data route:** Ask whether king is in check, then identify legal escapes; include non-check and multiple valid defenses; no auto-filtering of candidate answers for the rule test.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Board enforces legality, wrong but legal response, task merely asks best move.

**Independent validation lead:** none. Correct legal move paired with incorrect check identification must not count as full check awareness.

### CG-07-05 — Checkmate recognition

**Canonical FIRE:** Identifies a legal forced mate at a tested depth, or fails when a meaningful mate opportunity exists and is lost.

**Canonical MUST NOT FIRE:** Checks without mate, equivalent mating routes, or a longer sound mate when measuring only recognition rather than speed.

**Build / operational definition (move+player; dependencies MATE,AS):** Compute shortest forced mate N via legal AND/OR search or exact oracle; enumerate first moves preserving a forced mate; record selected mate, missed mate or alternate longer mate separately. Aggregate by tested depth and independent attempts.

**Active diagnostic or data route:** Uncued mate opportunities at declared depth with equivalent lines and no-mate controls; play against relevant defenses.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Checks without mate, equivalent mate, longer mate counted as failure of recognition.

**Independent validation lead:** mate, mateIn1/2/3/4/5 (verify actual tags). Use positions with same checks but escaping defense; independently verify shortest depth and chosen continuation.

### CG-07-09 — Single-move threat recognition

**Canonical FIRE:** Recognizes a concrete threat executable on the opponent's next turn if not addressed, with a sound response available.

**Canonical MUST NOT FIRE:** Threats needing additional setup, harmless attacks or threats neutralized by stronger counterplay.

**Build / operational definition (move; dependencies TH,Q):** Restrict TH to consequences on opponent's very next turn; require at least one adequate response; classify actual move by whether it removes or outweighs same threat. Only behavioral execution observed; assessment required for direct recognition.

**Active diagnostic or data route:** Select move against an actionable next-turn threat, with harmless attack and stronger counterplay controls.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Two-move setup, harmless attack, sound counter-threat.

**Independent validation lead:** defensiveMove (proxy). Same attacked square but pinned attacker unable to execute; must not produce threat opportunity.

### CG-07-10 — Two-move threat recognition

**Canonical FIRE:** Recognizes a meaningful threat requiring a two-move attacking continuation through plausible defense, and responds adequately.

**Canonical MUST NOT FIRE:** One-move threats, speculative lines depending on cooperation, or impossible prevention.

**Build / operational definition (move; dependencies TH,Q):** Require threat proof with minimum two opponent moves through meaningful defenses, no equivalent immediate payoff, and viable prevention now; compare chosen response to threat-neutralizing set.

**Active diagnostic or data route:** Predict the opponent continuation and play defense against a verified two-attacking-move threat; compare one-move and unforced threats.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** One-move threat, cooperative line, inevitable loss.

**Independent validation lead:** defensiveMove (proxy). Add a legal defensive reply that breaks two-move threat; must withdraw proof or abstain.

### CG-07-11 — Development understanding

**Canonical FIRE:** Recognizes a sound opportunity to activate an undeveloped piece in the opening, or shows repeated avoidable delay.

**Canonical MUST NOT FIRE:** Forced defense, already useful piece, sound pawn move or tactical exception to opening principles.

**Build / operational definition (move+player; dependencies ACT,Q,H):** Track original undeveloped minor pieces via replay; find legal development moves that improve useful influence without loss; actual development earns application credit; missed credit requires causal delay/weakness and superior development alternative. Aggregate repeated eligible delays.

**Active diagnostic or data route:** Mixed opening positions with useful development, forced defense and sound tactical/pawn alternatives; play move then identify its purpose.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Forced defense, sound center pawn move, already useful piece, equivalent plans.

**Independent validation lead:** none. Sound pawn move or necessary retreat in identical opening setup must not be a miss.

### CG-07-15 — Foundational skill readiness

**Canonical FIRE:** Multiple independently tested core abilities meet agreed proficiency criteria with enough opportunities to support advancement.

**Canonical MUST NOT FIRE:** Displayed rating, one successful puzzle, or filling missing foundational tests with guessed scores.

**Build / operational definition (composite; dependencies AS,AG):** Require validated essential skill outcomes (movement, check, mate, safety, capture, special rules) with independent tasks across constraints and proficiency lower bounds meeting predeclared curriculum standard; emit readiness only if every essential requirement is met.

**Active diagnostic or data route:** Adaptive foundational battery spanning independently graded core skills; retain unknown domains and do not use one puzzle or rating to fill them.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Rating, guessed missing grades, single solved puzzle.

**Independent validation lead:** none. Remove one essential skill's evidence or inject repeated rule failures; readiness must be withheld.

### CG-08-14 — Deflection

**Canonical FIRE:** Forces or induces a defender away from a specific duty, and exploiting that abandoned duty is central to the gain.

**Canonical MUST NOT FIRE:** A defender merely moving, capture of defender labeled deflection without displacement, or a follow-up unrelated to its duty.

**Build / operational definition (move; dependencies TACT,Q):** Identify defender d and duty asset/square x before move; prove a forcing line induces d to leave duty without capturing d, then exploits x. Enumerate relevant replies and link payoff to lost duty using attack/defense graph and legal continuations.

**Active diagnostic or data route:** Play a move diverting a specific defender, then exploit the abandoned duty against relevant replies; hard negative with unrelated capture.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Defender just moves, captured defender, unrelated gain.

**Independent validation lead:** deflection. Replace defended target with harmless empty square or alternative adequate defender; same forcing move must not prove deflection.

### CG-08-15 — Decoy

**Canonical FIRE:** Lures an enemy piece onto a specific unfavorable square where a concrete follow-up becomes possible.

**Canonical MUST NOT FIRE:** Any forced move or capture without destination-specific consequence, or merely diverting a defender from a duty.

**Build / operational definition (move; dependencies TACT,Q):** Find induced opponent move to destination x; prove subsequent tactic specifically uses x (fork, pin, mate, capture), and credible alternative defense cannot avoid equivalent payoff; record destination witness.

**Active diagnostic or data route:** Choose lure and follow-up exploiting the target destination; contrast forced move without square-specific payoff.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Forced move with payoff independent of destination, mere duty removal.

**Independent validation lead:** attraction (overlap, not exact decoy label). Use same lure but alternate square with no tactical follow-up; destination-dependent claim must fail.

### CG-08-16 — Attraction

**Canonical FIRE:** An offered capture, exchange or forcing move draws a target onto a square necessary for the ensuing tactic; decoy is a related label.

**Canonical MUST NOT FIRE:** Target moving to an arbitrary square, payoff independent of destination or no credible follow-up.

**Build / operational definition (move; dependencies TACT,Q):** Detect offered capture/exchange or forcing invitation; trace target onto necessary square; verify continuation uses target location and offer is sound under best feasible replies. Reuse 08-15 witness with offer subtype; allow overlapping tags but one episode.

**Active diagnostic or data route:** Select offered capture or forcing attraction, then prove payoff on the destination; contrast arbitrary destination and simple deflection.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Arbitrary target displacement or cooperation-only payoff.

**Independent validation lead:** attraction. Remove offer or alter destination to safe square; original attraction proof must not survive.

### CG-08-27 — Promotion combination

**Canonical FIRE:** A concrete forcing sequence makes promotion or its threat decisive to a material or mating outcome.

**Canonical MUST NOT FIRE:** An ordinary advancing pawn with no forced tactical payoff, or promotion unrelated to the combination.

**Build / operational definition (move; dependencies TACT,Q):** Trace identified pawn through legal forcing tree; prove promotion or credible imminent promotion changes opponent replies and causes decisive material/mate outcome. Include underpromotion options and defender alternatives.

**Active diagnostic or data route:** Play promotion combination against best defense; include ordinary passers without forced payoff and alternative promotions.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Routine advance, unrelated promotion, speculative race.

**Independent validation lead:** promotion (subset), advancedPawn (proxy). Block promotion while preserving unrelated gain; promotion-attributed label must disappear.

### CG-08-28 — Perpetual check

**Canonical FIRE:** A repeatable checking mechanism secures a draw against best feasible defense; tactical success includes recognizing or allowing it where consequential.

**Canonical MUST NOT FIRE:** Several checks without sustainable repetition or draw, checkmate instead, or optional repetition that sacrifices a clear win when labeled successful.

**Build / operational definition (move+player; dependencies TACT,H,TB):** Search checking cycles on full repetition identity (side, rights, en passant); verify defender cannot escape into a loss for checking side and repetition/draw is enforceable; check history and draw rules; assess whether choosing/allowing draw preserves or loses prior outcome.

**Active diagnostic or data route:** Play checks to preserve a draw through a legal repeatable mechanism; include escapable checks and winning alternatives.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** One optional cycle, mate, escapable checks, draw thrown away from win labeled success.

**Independent validation lead:** none. Add one safe escape reply or a non-repeating rights change; no perpetual proof. Compare exact small endings.

### CG-08-29 — Windmill combination

**Canonical FIRE:** Repeated alternating discovered checks and captures exploit a recurring forced king response, yielding material or other decisive benefit.

**Canonical MUST NOT FIRE:** Single discovered check, a series of checks without the recurring mechanism, or no useful payoff.

**Build / operational definition (move+player; dependencies TACT,H):** Track at least two repetitions of discovered check/forced king movement and intervening capture by uncovering piece; verify legal branches and material or decisive payoff from recurring pattern; preserve episode ID.

**Active diagnostic or data route:** Execute repeated discovered-check/capture cycle against forced king moves; distinguish single discovery and unrelated captures.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Single discovered check, voluntary king shuffle, no gain.

**Independent validation lead:** discoveredCheck (proxy). Break one forced king response while keeping checks; windmill proof must fail.

### CG-08-31 — Sacrificial combination

**Canonical FIRE:** Voluntary material investment enables a concrete forcing sequence with adequate compensation or decisive payoff.

**Canonical MUST NOT FIRE:** Forced material loss, equal exchange, unsound sacrifice, or payoff only after opponent cooperation.

**Build / operational definition (move; dependencies TACT,Q):** Identify voluntary material offer with a sound non-sacrificial alternative or avoidable loss; enumerate acceptance/decline; prove compensation or decisive forcing gain attributable to invested piece, using material ledger and legal tree.

**Active diagnostic or data route:** Choose sacrifice then complete forcing compensation line; mix refuted sacrifices and equal exchanges.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Forced loss, equal exchange, unsound offer, cooperation-only gain.

**Independent validation lead:** sacrifice. Refutable lookalike sacrifice with same initial material loss must not qualify; test against stronger defense.

### CG-08-32 — Counter-tactic

**Canonical FIRE:** Responds to a real opponent tactic or threat with a distinct sound tactical resource that neutralizes or outweighs it.

**Canonical MUST NOT FIRE:** Ordinary defense, irrelevant counterattack, or a tactic played when no consequential opposing threat exists.

**Build / operational definition (move; dependencies TH,TACT,Q):** Require existing real opposing tactic, viable response; prove distinct own tactical mechanism played, neutralizing or outweighing threat under relevant replies. Link both threat IDs and compare to ordinary defenses.

**Active diagnostic or data route:** Find a sound distinct counter-tactic versus a real opposing threat; compare ordinary defense and unsound counterattack.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** No opposing threat, unrelated attack, insufficient counterplay.

**Independent validation lead:** defensiveMove (proxy). Keep own tactic but remove opponent threat; counter-tactic must disappear while motif remains.

### CG-08-34 — Exchange sacrifice

**Canonical FIRE:** Voluntarily gives a rook for a minor piece (possibly with additional material) with identifiable compensation or a forcing goal; classify soundness separately.

**Canonical MUST NOT FIRE:** Forced rook loss, rook traded for equivalent major material, or generic pawn sacrifice.

**Build / operational definition (move; dependencies TACT,Q):** Trace voluntary rook-for-minor transaction (including extra pawns), record compensation mechanism separately from soundness; require credible positional/forcing goal and an alternative avoiding involuntary loss.

**Active diagnostic or data route:** Choose rook-for-minor concession and identify compensation or forcing goal; separately grade soundness and voluntariness.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Rook forced lost, major-piece exchange, equal material unrelated to rook-minor transaction.

**Independent validation lead:** sacrifice (proxy). Rook trapped with forced loss to bishop must not count voluntary; equal exchange negative.

### CG-08-36 — Mating net

**Canonical FIRE:** A coordinated arrangement restricts king escape and creates a concrete forced or compelling mating threat, central to the move sequence.

**Canonical MUST NOT FIRE:** King exposure alone, ordinary check, speculative attack without credible mate or an unrelated material tactic.

**Build / operational definition (move; dependencies MATE,TACT):** Map enemy king escape squares, blockers and attacks; identify at least two functionally cooperating attacking pieces and prove mating threat via legal response search. Fire only if confinement is necessary to the mating mechanism.

**Active diagnostic or data route:** Select move creating mating net, then solve opponent escapes; compare exposed king with no credible mate.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Exposed king, ordinary check, speculative attack.

**Independent validation lead:** mate (proxy), exposedKing (proxy). Free a flight square with legal escape and no mate; mere net geometry must not fire.

### CG-08-37 — Tactical opportunity recognition

**Canonical FIRE:** A meaningful sound tactic is available; player selects a move realizing it or an equivalent tactical solution, or misses it when the gain is forgone.

**Canonical MUST NOT FIRE:** Tactic only against inferior replies, equivalent non-tactical win treated as miss, or no reasonable chance to identify it under assessment policy.

**Build / operational definition (move; dependencies TACT,Q):** Enumerate sound consequential tactical solutions before m; credit equivalent gain regardless of motif; miss only if actual m forfeits verified payoff without equal non-tactical alternative. Record opportunity even when missed.

**Active diagnostic or data route:** Mixed uncued positions with tactical and nontactical winning choices; accept equivalent solutions and record actual missed opportunity only when payoff forgone.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Tactic works only against weak reply, equally good quiet solution.

**Independent validation lead:** advantage/crushing/mate (sampling only). Multiple equivalent winning alternatives must not be marked missed; audit denominator independently.

### CG-08-38 — Tactical false positive

**Canonical FIRE:** In assessment the player asserts a tactic that fails, or in games chooses a move whose apparent tactical idea is concretely refuted; label intent uncertain.

**Canonical MUST NOT FIRE:** Any bad move with no identifiable tactical mechanism, sound practical sacrifice, or a correct line with alternate execution.

**Build / operational definition (move+player; dependencies TACT,AS,Q):** In assessment record submitted tactical mechanism/line; refute with legal defense. In games label only objectively identifiable attempted mechanism (e.g. apparent fork) with explicit refutation; do not assert intention. Fire on refuted mechanism with avoidable cost.

**Active diagnostic or data route:** Ask player to submit candidate tactic/line before revealing defense; test refutable apparent ideas alongside sound sacrifices; game proxy cannot establish belief.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Generic blunder, valid sacrifice, alternative execution.

**Independent validation lead:** none. Bad quiet move with no tactical witness must not fire; plausible but sound sacrifice must stay silent.

### CG-08-39 — Tactical execution failure

**Canonical FIRE:** After correctly initiating a combination, a later independent choice unnecessarily loses its available payoff.

**Canonical MUST NOT FIRE:** Opponent changes position such that original line is no longer valid, forced reply or equivalent continuation.

**Build / operational definition (player; dependencies TACT,H,Q):** Create combination episode at verified initiating move; after every actual opponent response reprove remaining payoff and sound continuations; fire once when a later discretionary choice loses still-available payoff.

**Active diagnostic or data route:** Start from verified combination, let player complete independent later choices against varying relevant defense; distinguish opponent invalidation.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Plan invalidated by opponent, forced reply, equivalent continuation.

**Independent validation lead:** none. Replay same start with different defense removing original line; must not blame later player move unless fresh opportunity proven.

### CG-08-40 — Tactical depth

**Canonical FIRE:** Demonstrated success or failure on tactics whose consequential solution requires the specified number of moves against relevant defenses.

**Canonical MUST NOT FIRE:** Counting forced cleanup after the decisive point, guessing depth from game moves, or assuming long engine PV means difficult tactic.

**Build / operational definition (move+player; dependencies TACT,AS):** Use bounded AND/OR proof to find minimum attacker decisions until decisive payoff, excluding forced cleanup; record proof depth and branches, grade actual move or full assessment by outcome. If shortest proof unresolved, depth unknown.

**Active diagnostic or data route:** Use proof-depth bands ending at decisive consequence, not PV length; test novel puzzles at each depth and compare eligible success/failure.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Long PV, recapture cleanup, guessed internal calculation.

**Independent validation lead:** short/long/veryLong (length proxy only). Same decisive tactic plus appended forced captures must retain same depth bin.

### CG-08-41 — Tactical defense

**Canonical FIRE:** A real preventable tactical threat exists and player neutralizes it or chooses sufficient counterplay; miss if avoidably permits payoff.

**Canonical MUST NOT FIRE:** Harmless pattern, unavoidable tactic or better counterattack labeled failure.

**Build / operational definition (move; dependencies TH,TACT,Q):** Find verified opposing tactical mechanism and sound prevention set; actual m succeeds if eliminates or outweighs mechanism; misses if it permits same avoidable payoff. Deduplicate same threat.

**Active diagnostic or data route:** Uncued tactical prevention tasks with real threats and counterplay; grade actual neutralization and meaningful payoff prevented.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Harmless pattern, forced loss, superior counterattack.

**Independent validation lead:** defensiveMove (candidate positives). A quiet saving move outside PV must count; threat already inevitable must be ineligible.

### CG-08-42 — Hidden tactic recognition

**Canonical FIRE:** Recognizes a sound non-obvious tactic whose decisive mechanism is not an immediate routine capture/check, under a defined difficulty standard.

**Canonical MUST NOT FIRE:** Every long tactic, obvious forced mate, or unsupported claim that a pattern was hidden to the player.

**Build / operational definition (move+player; dependencies TACT,DIFF):** Require verified tactic whose key is nonroutine (quiet or concealed mechanism) plus independently calibrated difficulty for reference skill; credit sound equivalent solutions; otherwise label only quiet tactic, not hidden.

**Active diagnostic or data route:** Use independently calibrated nonobvious tactical items including quiet keys and obvious controls; report operational nonobviousness, not player thoughts.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Long obvious forced mate, difficulty inferred from m.

**Independent validation lead:** quietMove (proxy). Obvious quiet mate at low empirical difficulty must not qualify hidden; verify rating-stratified difficulty.

### CG-08-43 — Multiple-threat handling

**Canonical FIRE:** Addresses two or more independently meaningful threats through a sound response or necessary prioritization.

**Canonical MUST NOT FIRE:** One threat expressed multiple ways, harmless attacks or position where no adequate response exists.

**Build / operational definition (move; dependencies TH,Q):** Enumerate distinct meaningful opponent threat IDs (target/mechanism); find sound move that answers both or correctly prioritizes with least unavoidable loss; compare m to viable responses and verify actual residual threat.

**Active diagnostic or data route:** Give genuinely independent multiple threats, accept moves addressing both or justified priority; include duplicate threat labels and impossible defense.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Same threat duplicated, harmless threat, no adequate choice.

**Independent validation lead:** defensiveMove (proxy). Two tags on same threatened queen must yield one threat; unavoidable double loss not a failure.

### CG-08-44 — Tactical anticipation

**Canonical FIRE:** A sound move prevents a specific plausible future tactical threat that would otherwise be available, without unnecessary cost.

**Canonical MUST NOT FIRE:** Generic prophylaxis, imagined threat against cooperative moves, or claiming player intent from preventative outcome alone.

**Build / operational definition (move; dependencies TH,TACT,Q):** Compare sound candidate continuations: played quiet move disables specific plausible opponent setup and follow-up tactic that would exist after a reasonable non-preventive alternative; prove target mechanism and absence after m without illegal null moves.

**Active diagnostic or data route:** Choose preventative move against specific future tactic; ask for predicted threat optionally; prove relevant continuation and include harmless prophylaxis controls.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Imagined cooperative threat, generic improvement, unsupported intent.

**Independent validation lead:** none. Change defender so tactic never works in either branch; prevention claim must vanish.

### CG-09-03 — Mate in three

**Canonical FIRE:** Shortest forced mate requires exactly three moves by the mating side; chosen continuation preserves the required mate for execution credit.

**Canonical MUST NOT FIRE:** Shorter mate, unforced line, or confusing three plies with three moves.

**Build / operational definition (move; dependencies MATE):** Exhaust legal mate search for N=1,2,3 attacker turns; opportunity iff minimum proven N=3; credit m preserving mate within remaining two attacker turns, separate slower forced mate from failure of recognition.

**Active diagnostic or data route:** Verified shortest mate exactly three; play against all meaningful replies; accept any required-length route under stated objective.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Mate in 1/2, unforced PV, confusing plies.

**Independent validation lead:** mateIn3. Exact brute-force oracle on bounded fixtures; shorter mate labeled three refutes.

### CG-09-04 — Mate in four or more

**Canonical FIRE:** A verified forced mate of at least four moves exists under best defense; distinguish finding it from merely retaining a win.

**Canonical MUST NOT FIRE:** Speculative attack, uncertain mate evaluation, shorter mate or a sound win labeled a major error solely for missing a deep mate.

**Build / operational definition (move; dependencies MATE,Q):** Prove shortest mate >=4 by excluding 1–3 and establishing a deeper forced mate or trusted exact DTM; record depth lower/upper bound and preservation by m. A sound non-mate win is not major error merely for not selecting mate.

**Active diagnostic or data route:** Verified mate four or more; separate preserving forced mate from keeping a sound win; no major fault for sound alternative solely due to depth.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Unproven mate, shorter mate, winning alternate path.

**Independent validation lead:** mateIn4, mateIn5 (check export tags). Mate in 2 plus long PV must not classify deep; unknown proof remains abstained.

### CG-09-15 — Damiano's mate

**Canonical FIRE:** Queen delivers a close-range mate supported by an advanced friendly pawn on the adjacent file, typically against a confined edge king.

**Canonical MUST NOT FIRE:** Any queen-pawn attack, pawn not supporting the mating square, or missing mating confinement.

**Build / operational definition (move; dependencies MATE,TACT):** At actual or verified final mate require checking queen adjacent to king, pawn on adjacent file supports mating queen, king confined; verify pawn role via legal capture/escape witnesses. Use narrow source convention and coach adjudicate variants.

**Active diagnostic or data route:** Find/execute Damiano motif on reviewed diagrams and near-miss queen-pawn formations; verify pawn supports mating square and final mate.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Queen-pawn attack without mate or pawn support.

**Independent validation lead:** none. Remove supporting pawn in legal matched fixture so queen can be captured; motif must fail.

### CG-09-16 — Legal's mate

**Canonical FIRE:** The characteristic opening combination exposes or offers the queen while minor pieces deliver forced mate, typically bishops/knights against an uncastled king.

**Canonical MUST NOT FIRE:** Any queen sacrifice followed by mate or an opening trap where queen capture is not central to the mating mechanism.

**Build / operational definition (move+player; dependencies MATE,H,TACT):** In early game find queen offer (typically pinned minor piece moves), opponent capture branch and forced minor-piece mate with uncastled king; require offer central to trap, handle declined offer separately; verify all defenses before calling combination sound.

**Active diagnostic or data route:** Play the opening queen offer and minor-piece mating line; include queen sacrifices without the mechanism and alternate defenses.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Any queen sacrifice with unrelated mate, unsound trap against best defense.

**Independent validation lead:** none. Same queen offer but opponent has safe refutation; label trap attempt, not proven forced Legal mate.

### CG-09-20 — Rook and bishop mate

**Canonical FIRE:** Rook and bishop jointly deliver or constrain the final mate with both playing necessary roles.

**Canonical MUST NOT FIRE:** Bishop elsewhere without essential control, or ordinary rook mate.

**Build / operational definition (move; dependencies MATE,TACT):** Verify terminal mate and rook/bishop participation; enumerate king escapes, captures and interpositions; prove each piece provides nonredundant constraint or checking/support duty. Match actual final pattern, or forced tree for opportunity.

**Active diagnostic or data route:** Complete rook-and-bishop mating net; test each piece's essential role and ordinary rook-mate negative.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Bishop incidental, rook mates unaided.

**Independent validation lead:** pillsburysMate/morphysMate/operaMate (subtypes; verify tag spelling). Add or remove redundant bishop in legal fixture; ordinary rook mate must not qualify.

### CG-09-26 — Scholar's mate defense

**Canonical FIRE:** Prevents or answers the recognizable early queen-bishop attack on f7/f2 before a feasible quick mate occurs, without needless concession.

**Canonical MUST NOT FIRE:** Any f-pawn defense, nonexistent threat, or merely surviving because opponent misses mate.

**Build / operational definition (move; dependencies TH,Q,H):** Opening f7/f2 attack involving enemy queen+bishop; verify immediate or feasible quick mate threat through legal continuations; enumerate non-conceding defenses, credit actual one; miss only if allows proven mate mechanism.

**Active diagnostic or data route:** Play early positions containing actual scholar-mate threat and harmless queen sorties; grade prevention without needless concessions.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Routine f-pawn defense, threat absent, survival through opponent mistake.

**Independent validation lead:** attackingF2F7 (proxy). Same queen/bishop shape but covered mating square; no opportunity.

### CG-09-31 — Failure to convert overwhelming material

**Canonical FIRE:** A clearly winning material/position advantage with realistic mating resources is lost, drawn or squandered by avoidable play.

**Canonical MUST NOT FIRE:** Timeout or disconnect reported as board failure, forced theoretical draw, material count without genuine winning prospects.

**Build / operational definition (player; dependencies H,TB,Q):** Track objectively won mating-material episode using exact WDL or stable verified winning evidence; require independent avoidable outcome-changing move, actual termination reason and final board state; record loss/draw of win separately from timeout.

**Active diagnostic or data route:** Playable overwhelming-material wins with exact/verified result and sufficient clock; record board loss, flag and voluntary stop separately.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Theoretical draw, insufficient mating resources, flag/disconnect.

**Independent validation lead:** none. Known drawn wrong-bishop ending with material edge must not qualify; exact won-to-drawn example must.

### CG-10-01 — Opening repertoire strength

**Canonical FIRE:** Records quality and outcomes from meaningful samples in a recognizable opening family, adjusted for context.

**Canonical MUST NOT FIRE:** Raw win rate alone, tiny samples, transpositions counted twice or losses decided far later attributed to opening.

**Build / operational definition (player; dependencies OPEN,H,Q):** Group games by canonical opening family and color after transposition normalization; compute opening-window sound-choice rate and player-relative outcome/eval at boundary, separate game result, match rating/time/difficulty; require uncertainty/sample coverage.

**Active diagnostic or data route:** Real opening-family sample is primary; representative unlabelled repertoire positions test competence separately, not win rate.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Raw win rate, tiny samples, late blunders blamed on opening.

**Independent validation lead:** none. Keep opening moves identical but randomize late results; opening quality must not change.

### CG-10-02 — Opening repertoire coverage

**Canonical FIRE:** A common relevant opponent response leads to a position the player has demonstrably prepared or handled competently; gap if repeated relevant responses lack such evidence.

**Canonical MUST NOT FIRE:** Rare irrelevant lines, unknown prep, or assuming every unplayed response is a knowledge gap.

**Build / operational definition (player; dependencies OPEN,AS,H):** Estimate common opponent branches from external opening corpus within declared rating/time pool; at reached repertoire nodes count relevant reply branches with demonstrated competent response/prep; distinguish never assessed from repeated observed failures.

**Active diagnostic or data route:** Offer common untested replies to documented repertoire; record prior exposure and independent response competence; unknown preparation remains unknown.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Rare branches, unseen prep labeled ignorance.

**Independent validation lead:** none. Unplayed but explicitly studied branch must count prep; unseen branch without evidence stays unknown.

### CG-10-03 — Opening depth

**Canonical FIRE:** Player demonstrably sustains competent play through known repertoire positions to a meaningful branching point.

**Canonical MUST NOT FIRE:** Number of book moves alone, forced moves, transpositions mistaken for unfamiliarity or memorization claimed without evidence.

**Build / operational definition (player; dependencies OPEN,H):** Traverse personal known-position graph until verified novelty/meaningful branch; count independent sound choices and depth per game, stop forced chains from inflating demonstrated depth. Summarize distribution over families.

**Active diagnostic or data route:** Play familiar line up to branching then independently continue; track sound alternatives and forced steps, no memorization claim without direct evidence.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Book ply count, forced moves, transpositions treated new.

**Independent validation lead:** none. Insert forced recapture sequence; independent depth must not rise solely due to it.

### CG-10-04 — Opening recall failure

**Canonical FIRE:** In a previously studied or demonstrated repertoire position, fails to reproduce or identify an intended sound line when asked, or repeatedly makes a known inferior deviation.

**Canonical MUST NOT FIRE:** Unstudied position, sound alternative, deliberate repertoire change or claim of forgetting based only on PGN.

**Build / operational definition (player; dependencies OPEN,AS,H,Q):** Match prior study/competent exposure dated before decision to position identity and intended sound repertoire alternatives. Grade explicit recall task or repeated inferior deviation; game result label execution failure, not forgetting.

**Active diagnostic or data route:** Delayed unprompted task at previously studied node with accepted sound alternatives; separate known exposure from asserted recall.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Unstudied position, sound alternative, deliberate change.

**Independent validation lead:** none. Sound new repertoire move must not count recall failure; remove study timestamp => unknown.

### CG-10-05 — Opening understanding

**Canonical FIRE:** Can explain or execute typical plans in representative positions, including plausible deviations.

**Canonical MUST NOT FIRE:** Memorized moves alone, unrelated strategic success, or one unusual variation not representative of the opening.

**Build / operational definition (player; dependencies OPEN,AS,PLAN):** Use reviewed representative repertoire structures with plausible deviations; ask objective and independent implementing move/line; compare to valid plan-action pairs, aggregate varied new positions.

**Active diagnostic or data route:** Choose appropriate plan then execute it against plausible opening deviations; no credit from memorized line alone.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Memorized line, unrelated tactic, one unusual position.

**Independent validation lead:** none. Actor reproduces book but fails novel plan tasks; understanding cannot be awarded on book alone.

### CG-10-06 — Opening deviation handling

**Canonical FIRE:** At a verified departure from familiar theory/repertoire, makes sound or avoidably inferior independent choices in the following position.

**Canonical MUST NOT FIRE:** An unfamiliar move order reaching known position, forced continuation or unknown personal repertoire treated as known.

**Build / operational definition (player; dependencies OPEN,H,Q):** Find first true out-of-repertoire node using position keys and prior exposure; score next 3 independent player choices (proposed window, test sensitivity), relative to sound alternatives and matched difficulty; exclude forced moves.

**Active diagnostic or data route:** Play from verified departure from own known repertoire; compare first independent choices with familiar control positions.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Transposed familiar position, unknown repertoire, forced moves.

**Independent validation lead:** none. Same position via alternate move order must not trigger deviation.

### CG-10-08 — Opening trap recognition

**Canonical FIRE:** Identifies and exploits an actual unsound opening move through its concrete trapping/refutation mechanism.

**Canonical MUST NOT FIRE:** Playing a memorized line against sound defense, unrelated tactic, or trap attempt that is itself unsound.

**Build / operational definition (move; dependencies OPEN,TACT,Q):** Identify opponent opening move via predecessor replay and explicit engine/refutation proof; verify known trap signature or concrete trapping mechanism; actual m must realize refutation rather than unrelated gain. Requires opponent decision analysis for unsoundness.

**Active diagnostic or data route:** Find refutation of known unsound opening trap; include harmless similar move order and alternate correct punishment.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Sound book line, unrelated tactic, refutable trap.

**Independent validation lead:** opening (context only), crushing (proxy). Sound defense in same opening should not trigger; verify trap refutation branch independently.

### CG-10-10 — Repeated-piece movement

**Canonical FIRE:** Moves an already developed piece again during opening at avoidable cost while useful development is available.

**Canonical MUST NOT FIRE:** Forced retreat, gain of tempo, sound tactical maneuver or planned redeployment.

**Build / operational definition (move; dependencies OPEN,H,ACT,Q):** Track piece identity from initial position; in opening detect already developed piece moving again; prove sound development of another piece available and actual repeat loses useful tempo/safety through concrete mechanism.

**Active diagnostic or data route:** Choose useful development vs moving same piece again in reviewed opening tasks; tactical necessity negative.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Forced retreat, attack with tempo, planned redeployment.

**Independent validation lead:** none. Repeated knight move winning tempo with no loss must remain negative.

### CG-10-11 — Premature queen development

**Canonical FIRE:** Queen enters play early and becomes exposed to avoidable tempo loss or tactical vulnerability that a sound alternative avoids.

**Canonical MUST NOT FIRE:** Sound theoretical queen move, useful check or queen move that cannot be exploited.

**Build / operational definition (move; dependencies OPEN,TH,Q,H):** Find early queen departure while development pending; prove legal opponent harassment/attack yields meaningful tempo or material cost vs sound alternative; record concrete reply and loss mechanism.

**Active diagnostic or data route:** Test early queen sortie that loses tempi vs justified queen activity; require actual consequence.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Theoretical queen move, safe check, harmless attack.

**Independent validation lead:** none. Queen sortie with no viable harassment or better alternative must not fire.

### CG-10-12 — Excessive pawn moves

**Canonical FIRE:** Unnecessary opening pawn moves repeatedly delay essential development or create meaningful weakness.

**Canonical MUST NOT FIRE:** Required pawn moves, sound center occupation, fianchetto setup or thematic breaks.

**Build / operational definition (player; dependencies OPEN,H,ACT,Q):** Collect opening pawn moves that causally delay useful development or weaken meaningful squares relative to sound alternatives; count repeated independent avoidable events per eligible opening pawn decision.

**Active diagnostic or data route:** Choose development or pawn move in matched opening situations; supported pawn moves and forced responses are controls.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Required central occupation, fianchetto, thematic break.

**Independent validation lead:** none. Many sound pawn moves in known opening should yield zero harmful events.

### CG-10-14 — Inappropriate castling

**Canonical FIRE:** Castling makes king materially more vulnerable or loses a necessary tempo compared with safe alternatives.

**Canonical MUST NOT FIRE:** Castling into an attack that can be adequately defended, inevitable danger or mere opposite-side castling.

**Build / operational definition (move; dependencies TH,Q,H):** If board.is_castling(m), compare king danger and required urgent tempo after castling vs legal alternatives; prove concrete attack or urgent loss caused by castling, not mere exposed appearance.

**Active diagnostic or data route:** Choose castle now, delay, or other sound move with verified safety/urgency; legal castle alone is not best.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Safe opposite-side castle, inevitable threat, defensible attack.

**Independent validation lead:** castling (positive move context, not error label). Safe castle into apparent pressure must not fire; legal opponent refutation required.

### CG-10-16 — Opening time waste

**Canonical FIRE:** Repeated disproportionate time use in demonstrated familiar or straightforward opening decisions with meaningful later clock cost.

**Canonical MUST NOT FIRE:** Unfamiliar deviations, complex theory, deliberate verification or missing clocks.

**Build / operational definition (player; dependencies OPEN,CLOCK,DIFF,H):** On previously demonstrated familiar low-difficulty independent opening choices, estimate personal/peer reference time at same time control and remaining clock; measure excess spend and later actual reserve deficit; report association not counterfactual cause unless budget accounting proves.

**Active diagnostic or data route:** Use documented familiar and novel opening positions with self-paced timer; track later time cost in actual games, not merely slow answer.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Novel theory, complex decisions, missing clocks, deliberate verification.

**Independent validation lead:** none. Inject equally long thinks only on novel difficult moves; opening waste must stay negative.

### CG-10-17 — Opening-to-middlegame transition

**Canonical FIRE:** At the end of familiar opening play, finds or misses sound independent moves establishing a workable middlegame plan.

**Canonical MUST NOT FIRE:** Forced continuation, vague phase boundary, or attributing a later unrelated blunder to transition.

**Build / operational definition (player; dependencies OPEN,PLAN,H,Q):** At verified repertoire exit, inspect first independent transition decisions; identify viable objective-action graph from structure; credit sound move advancing any viable plan, miss only with demonstrable concession and alternative.

**Active diagnostic or data route:** Begin at opening exit, select plan objective and play several independent moves versus plausible responses.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Forced continuation, vague boundary, unrelated later loss.

**Independent validation lead:** none. Two different reviewed viable plans both pass; late unrelated blunder not attributed.

### CG-10-18 — Opening advantage preservation

**Canonical FIRE:** After a meaningful opening advantage, subsequent independent moves preserve it or unnecessarily squander it within the defined transition window.

**Canonical MUST NOT FIRE:** Tiny fluctuating edge, forced tactical reversal, or advantage created only in late middlegame.

**Build / operational definition (player; dependencies OPEN,H,Q):** Establish stable meaningful edge at opening boundary, follow fixed independent-choice transition window; record preservation or attributable avoidable loss of edge with better candidate. Track opponent contributions separately.

**Active diagnostic or data route:** Play from verified opening advantage through a short coherent continuation; track preservation, compare real game episodes separately.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Tiny fluctuations, forced reversal, later-created edge.

**Independent validation lead:** none. Change late middlegame result only; transition label invariant.

### CG-10-19 — Opening disadvantage recovery

**Canonical FIRE:** Improves a genuine opening disadvantage through sound subsequent play while relevant recovery opportunities exist.

**Canonical MUST NOT FIRE:** Opponent gifts alone, tiny evaluation variation or position already equal.

**Build / operational definition (player; dependencies OPEN,H,Q,OPP):** Start at verified opening disadvantage; identify subsequent sound recovery choices and actual edge change; require own resource materially contributes versus alternative, separately label opponent gifts.

**Active diagnostic or data route:** Play from recoverable opening disadvantage against fixed opponents; grade own resistance and distinguish opponent gifts.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Opponent gift alone, tiny fluctuation, already equal.

**Independent validation lead:** none. Replay gift after routine forced response; no player-created recovery credit.

### CG-10-20 — White repertoire effectiveness

**Canonical FIRE:** Records opening quality and results from White's relevant repertoire positions under comparable context.

**Canonical MUST NOT FIRE:** Mixing Black games, tiny samples or attributing all game results to opening choice.

**Build / operational definition (player; dependencies OPEN,H,Q):** Apply 10-01 aggregation strictly to White, family and reached positions; report opening quality and results separately with intervals and exposure.

**Active diagnostic or data route:** White-repertoire slice from real games; optional matched White opening tasks provide separate competence evidence.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Black games, small samples, raw outcome attribution.

**Independent validation lead:** none. Flip color labels while keeping White cohort fixed; Black records must not alter White rate.

### CG-10-21 — Black repertoire effectiveness

**Canonical FIRE:** Records opening quality and results for Black by opponent first-move family and defense actually reached.

**Canonical MUST NOT FIRE:** Mixing White games, ignoring opponent variation, or treating normal first-move disadvantage as weakness.

**Build / operational definition (player; dependencies OPEN,H,Q):** Apply 10-01 to Black, stratify by opponent first move and reached defense, compare color-specific baseline rather than zero evaluation.

**Active diagnostic or data route:** Black-repertoire slice by White's opening; optional matched Black defense tasks, not substitute for actual repertoire results.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** White games, normal first-move disadvantage, mixed defenses.

**Independent validation lead:** none. Normal slight White edge in sound Black defense must not count as repertoire weakness.

### CG-10-22 — Transposition recognition

**Canonical FIRE:** In an assessment or known repertoire, correctly handles the same relevant position reached through a different move order.

**Canonical MUST NOT FIRE:** Superficially similar structures with different rights, side to move or tactical details; PGN alone cannot prove recognition.

**Build / operational definition (player; dependencies OPEN,H,AS):** Canonicalize exact position including turn, rights, legal EP and history-sensitive state; identify different move orders reaching known node; grade independent sound response; direct recognition only in explicit task.

**Active diagnostic or data route:** Present equivalent positions reached by different move orders, randomized across spaced tasks; test invariant quality without revealing identity.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Similar but different rights, unfamiliar node, inferred intent.

**Independent validation lead:** none. Identical piece placement with different castling rights must not be merged.

### CG-10-23 — Repertoire suitability

**Canonical FIRE:** Repeated evidence shows a repertoire leads to position types in which player performs well or poorly relative to alternatives, with coverage and learning goals considered.

**Canonical MUST NOT FIRE:** Small win-rate sample, generic style label or declaring a sound opening unsuitable solely due to rating.

**Build / operational definition (player; dependencies OPEN,H,DIFF,AG):** Estimate each repertoire's distribution of reached structure/types, compare player skill on those types to viable repertoire alternatives with matched context and coverage; report supported suitability hypothesis, not causal counterfactual without comparative data.

**Active diagnostic or data route:** Map repertoire position types to independently validated player weaknesses; sample those types through drills, report suitability hypothesis not causal guarantee.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Generic style, sparse wins, rating alone.

**Independent validation lead:** none. Equalize structure-specific skill across types; suitability warning should vanish even if raw opening win rates differ.

### CG-10-24 — Repeated opening weakness

**Canonical FIRE:** Same opening position or functionally equivalent decision produces the same avoidable error across independent games.

**Canonical MUST NOT FIRE:** Different tactical positions with same ECO, duplicate transpositions in one game or deliberate sound experimentation.

**Build / operational definition (player; dependencies OPEN,H,TACT,Q):** Cluster independent reached positions by exact key or reviewed functional equivalence and verified causal error signature; count misses per eligible repeated opportunity, collapse transpositions within game.

**Active diagnostic or data route:** Repeat novel equivalents of recurrent opening mechanism after verified exposure; confirm recurrence across separate actual games.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Same ECO only, duplicates, sound experimentation.

**Independent validation lead:** none. Different tactical error in same opening must not merge; replay duplicate cannot create recurrence.

### CG-11-01 — Piece activity

**Canonical FIRE:** Chooses or misses a meaningful improvement in a piece's useful influence, with a sound alternative and no offsetting cost.

**Canonical MUST NOT FIRE:** Mobility count alone, unsafe activity or passive piece performing essential defense.

**Build / operational definition (move; dependencies ACT,Q):** Compare piece-specific useful influence before and after each viable move; require meaningful new safe access, target pressure or useful defensive contribution without larger cost. Credit chosen improvement; miss only when the opportunity is lost and actual move is materially inferior.

**Active diagnostic or data route:** Choose a useful piece-improving move with reviewed role objective and accepted quiet alternatives; compare mobility-only decoy.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Raw mobility, unsafe activity, vital static defender.

**Independent validation lead:** none. Increase pseudo-legal mobility into attacked squares; improvement must not fire.

### CG-11-02 — Worst-piece improvement

**Canonical FIRE:** An identifiable least effective piece can be usefully activated and this improvement matters; player realizes or needlessly misses it.

**Canonical MUST NOT FIRE:** Activating a piece at tactical cost, forced urgent defense or several equally good plans treated as failures.

**Build / operational definition (move; dependencies ACT,Q):** Rank own pieces by verified useful roles, not a scalar mobility count; require clearly ineffective piece with sound activation candidate that improves its role. Compare m against activation and equally valid priorities; negative only for avoidably inferior choice.

**Active diagnostic or data route:** Identify least effective relevant piece then choose sound activation; include positions where improving a different piece is better.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Essential stationary defender, urgent defense, equally good other plan.

**Independent validation lead:** none. Least mobile rook defending mate must not be labeled worst piece; review rank and alternative.

### CG-11-03 — Piece coordination

**Canonical FIRE:** Moves create or lose concrete cooperation among pieces toward shared threats, defense or strategic objectives.

**Canonical MUST NOT FIRE:** Pieces merely adjacent/aligned or independent attacks with no meaningful interaction.

**Build / operational definition (move; dependencies ACT,TH,Q):** Construct shared target/defense graph; detect newly complementary roles (support, line opening, mutual protection, coverage) whose joint action enables a useful threat or defense; compare actual loss of such interaction with viable alternative.

**Active diagnostic or data route:** Choose move coordinating pieces for a verified objective; compare superficial alignment without useful cooperation.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Adjacency, redundant attackers, independent attacks.

**Independent validation lead:** none. Remove one piece's claimed role in legal comparison; no change to mechanism refutes claimed cooperation.

### CG-11-04 — Mobility awareness

**Canonical FIRE:** Recognizes useful movement options or avoids meaningful self-restriction when it affects position quality.

**Canonical MUST NOT FIRE:** Raw legal-move count, necessary blockade, or restricted piece with valuable task.

**Build / operational definition (move; dependencies ACT,Q):** For relevant pieces compare safe useful destination/role sets under sound alternatives, including opponent replies. Credit avoiding self-restriction or improving meaningful options; miss only if lost useful options cause demonstrable concession.

**Active diagnostic or data route:** Select move preserving or increasing meaningful options; distinguish raw legal count and forced restriction.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Raw legal count, necessary blockade, useful constrained defender.

**Independent validation lead:** none. A blockade that reduces mobility but saves position must not count as restriction error.

### CG-11-05 — Space advantage utilization

**Canonical FIRE:** Uses genuine controlled territory to improve pieces, restrict opponent or prepare a sound breakthrough.

**Canonical MUST NOT FIRE:** Advanced pawns without stable control, overextension or mere possession of space.

**Build / operational definition (move; dependencies ACT,STRUCT,Q):** Identify stable territory controlled by pawn/piece network and safe entry squares; credit moves using that territory to improve pieces, restrict useful enemy options or prepare viable break; prove concrete benefit compared with alternatives.

**Active diagnostic or data route:** Exploit space via maneuver, break or restriction; play continuation; include overextension as negative.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Advanced pawns alone, overextension, static space.

**Independent validation lead:** none. Advanced unsupported pawn chain with exploitable holes must not establish space utilization.

### CG-11-06 — Cramped-position handling

**Canonical FIRE:** When genuinely restricted, finds sound freeing exchanges, breaks or maneuvers; miss if a viable freeing resource is needlessly lost.

**Canonical MUST NOT FIRE:** Unavoidable cramped structure, unsound freeing sacrifice or space disadvantage alone.

**Build / operational definition (move; dependencies ACT,STRUCT,Q):** Require cramped side with restricted useful piece destinations caused by structure/pressure, not tactical emergency alone; enumerate sound freeing trades, breaks, redeployments; grade actual move against resource set and opportunity loss.

**Active diagnostic or data route:** Find freeing break or exchange from cramped position; verify improvement versus unsound liberation.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Unavoidable restriction, unsound release, space count alone.

**Independent validation lead:** none. Same space deficit with no sound freeing move yields ineligible, not miss.

### CG-11-09 — Semi-open-file control

**Canonical FIRE:** Uses a file without own pawn to pressure enemy pawn or entry squares meaningfully.

**Canonical MUST NOT FIRE:** File with own pawn blocking, irrelevant rook placement or unsafe occupation.

**Build / operational definition (move; dependencies STRUCT,ACT,Q):** Use open_file_for and pawn_files to identify file with no own pawn and enemy pawn present; prove rook/queen pressure on that pawn or safe entry square is useful and sound. Credit actual use, miss only on avoidable meaningful loss of opportunity.

**Active diagnostic or data route:** Select rook/queen use of semi-open file with actual target or entry square; compare empty cosmetic placement.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Own pawn blocks, irrelevant rook, unsafe occupation.

**Independent validation lead:** none. Insert own pawn in file or defend target adequately; no useful semi-open-file claim.

### CG-11-11 — Bishop-pair utilization

**Canonical FIRE:** Retains or uses two bishops when their complementary long-range control is concretely advantageous, often in opening structure.

**Canonical MUST NOT FIRE:** Simply owning both bishops, unjustified refusal to exchange or blocked bishops without relevant potential.

**Build / operational definition (move; dependencies ACT,STRUCT,Q):** When two bishops cover opposite colors, compare sound retaining/activating candidates to trade alternatives; require concrete complementary useful coverage or long-range access that changes prospects; record chosen retention/use only when mechanism matters.

**Active diagnostic or data route:** Choose plan or exchange preserving useful bishop pair; include closed structures where surrendering pair is sound.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Merely owning bishops, justified trade, blocked pair with no benefit.

**Independent validation lead:** none. Closed structure where sound knight trade improves prospects must not be penalized.

### CG-11-12 — Good-bishop/bad-bishop awareness

**Canonical FIRE:** Recognizes and addresses meaningful restriction by own pawns on bishop's color complex, or exploits a more useful bishop.

**Canonical MUST NOT FIRE:** Color of pawns alone; active bad bishop outside chain, important defensive bishop or justified exchange.

**Build / operational definition (move; dependencies ACT,STRUCT,Q):** Map own pawn restrictions on bishop's color and safe rays; identify genuinely constrained bishop with no essential compensating role, or superior enemy bishop target. Credit viable reroute, pawn break or exchange that addresses restriction.

**Active diagnostic or data route:** Identify bishop restricted by own pawns then improve/exploit it; include bishop whose apparent restriction serves real defense.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Pawn color count alone, active bishop outside chain, essential defense.

**Independent validation lead:** none. Same-color pawns but bishop outside chain with active diagonal must not be called ineffective.

### CG-11-13 — Knight-versus-bishop judgment

**Canonical FIRE:** Chooses a sound trade or placement based on actual structure, mobility and tasks of knight versus bishop.

**Canonical MUST NOT FIRE:** Generic bishop superiority, material count alone, or equivalent trade.

**Build / operational definition (move; dependencies ACT,STRUCT,Q):** For relevant knight/bishop trade or placement compare each piece's safe access, stable outposts, pawn barriers, defensive tasks and resulting candidate quality; credit move only if those mechanism-specific differences support choice.

**Active diagnostic or data route:** Choose knight/bishop exchange or placement conditional on structure; reviewed counterexamples to generic bishop preference.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Generic bishop superiority, equivalent trades, material count only.

**Independent validation lead:** none. Reverse pawn structure from open to locked with corresponding role reversal; judgment cannot remain fixed to bishop.

### CG-11-14 — Strong-piece exchange

**Canonical FIRE:** Avoids an unnecessary exchange of an effective piece when keeping it is demonstrably more valuable.

**Canonical MUST NOT FIRE:** Sound simplification, equal trade with improved structure or no viable alternative.

**Build / operational definition (move; dependencies ACT,Q):** Identify effective piece with concrete useful role; compare exchange with viable keep-piece moves; fire preservation credit or harmful exchange only when resulting loss of role outweighs trade benefit under stable analysis.

**Active diagnostic or data route:** Choose preserve/exchange active own piece, grade ensuing role and quality; forced or beneficial trade negative.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Sound simplification, improved structure, forced exchange.

**Independent validation lead:** none. Trade strong bishop to win exact endgame; must not label unnecessary exchange.

### CG-11-15 — Weak-piece exchange

**Canonical FIRE:** Exchanges an ineffective piece for useful enemy piece or structural benefit when sound opportunity exists.

**Canonical MUST NOT FIRE:** Trading weak piece at greater cost, losing necessary defender or mere nominal equality.

**Build / operational definition (move; dependencies ACT,Q):** Identify own ineffective piece and viable exchange that removes useful enemy piece or gains structural benefit; evaluate post-exchange state and lost defensive duties. Credit if sound and attributable improvement, not just equal material.

**Active diagnostic or data route:** Find useful exchange of weak piece; distinguish equal but irrelevant trade.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Vital defender, trade at greater cost, nominal equality.

**Independent validation lead:** none. Weak-looking knight prevents mate; exchanging it must not qualify improvement.

### CG-11-16 — Prophylaxis

**Canonical FIRE:** Prevents a plausible consequential opponent plan at reasonable cost while preserving own chances.

**Canonical MUST NOT FIRE:** Generic defensive move, imagined threat, or unnecessary passive move against harmless idea.

**Build / operational definition (move; dependencies PLAN,TH,Q):** Generate plausible opponent objective and legal setup/continuation after sound alternative; identify concrete enabling relation removed by m; verify prevention reduces meaningful future danger while preserving own prospects.

**Active diagnostic or data route:** Predict specific opponent plan, choose sound preventative move; include urgent tactical alternatives and imaginary plan controls.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Imaginary plan, generic defense, costly passive move.

**Independent validation lead:** none. Same preventive move against opponent unable to execute plan must not receive prophylaxis credit.

### CG-11-17 — Overprotection

**Canonical FIRE:** Adds useful support to an important strategic point beyond immediate minimum, enabling freedom or stability elsewhere.

**Canonical MUST NOT FIRE:** Redundant defenders with no benefit, wasted tempo or obligatory defense only.

**Build / operational definition (move; dependencies ACT,PLAN,Q):** Identify strategic point and minimum adequate defense against verified threats; require added support above minimum creates durable benefit such as freeing another defender or permitting sound maneuver. Verify role change through viable continuation.

**Active diagnostic or data route:** Select extra support of key square when it frees resources; compare redundant overprotection without benefit.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Redundancy with no benefit, compulsory defense, wasted tempo.

**Independent validation lead:** none. Extra defender without any new freedom/stability should not fire; coach checks causal benefit.

### CG-11-18 — Initiative preservation

**Canonical FIRE:** Maintains actionable forcing pressure or ability to dictate play when it offers meaningful benefit.

**Canonical MUST NOT FIRE:** Repeated checks without threat, attack no longer sound or correct transition to consolidation.

**Build / operational definition (move; dependencies TH,ACT,Q):** Identify current actionable pressure constraining opponent useful replies; compare m to sound options preserving or converting pressure; credit preservation if meaningful benefit persists, miss only when avoidably lost without better conversion.

**Active diagnostic or data route:** Play initiative-preserving continuation against best responses; distinguish forcing moves without real pressure.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Harmless checks, justified consolidation, refuted attack.

**Independent validation lead:** none. Quiet move securing equivalent winning conversion must not be missed initiative.

### CG-11-19 — Positional sacrifice

**Canonical FIRE:** Voluntary material investment obtains credible durable non-material compensation (activity, structure, king exposure, restriction).

**Canonical MUST NOT FIRE:** Forced loss, immediate forcing material regain alone, or speculative compensation without adequate evidence.

**Build / operational definition (move; dependencies ACT,STRUCT,Q):** Track voluntary material investment using legal continuations and material ledger; rule out immediate forced material recovery as sole payoff; require sustained verified positional compensation with role/structure evidence and independent coach judgment on ambiguous cases.

**Active diagnostic or data route:** Choose positional material investment and identify durable compensation; include tactical payoff-only and refuted sacrifices.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Forced loss, tactical regain only, speculative compensation.

**Independent validation lead:** sacrifice (proxy only). Remove durable compensation mechanism while maintaining initial material loss; no positional-sacrifice credit.

### CG-11-20 — Restriction

**Canonical FIRE:** Meaningfully limits useful enemy piece activity or freeing plans by a sound move.

**Canonical MUST NOT FIRE:** Legal-move count reduction alone, harmless containment or self-restriction of greater cost.

**Build / operational definition (move; dependencies ACT,PLAN,Q):** Identify useful opponent destinations or freeing objective before move; prove m soundly removes them through stable control or structural constraint, compare own opportunity cost.

**Active diagnostic or data route:** Find sound restriction of opponent useful mobility; ensure no ignored urgent threat; compare cosmetic blocked square.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Raw move count reduction, harmless containment, greater self-restriction.

**Independent validation lead:** none. Block an irrelevant move while leaving actual freeing break intact; restriction claim must fail.

### CG-11-21 — Blockade

**Canonical FIRE:** Establishes stable effective restraint on a passed pawn or structural advance, often directly in front.

**Canonical MUST NOT FIRE:** Any piece before a pawn, easily removed blocker or pawn already harmless.

**Build / operational definition (move; dependencies STRUCT,TH,Q):** Use passed_pawns and forward to identify dangerous advance; find stable blocking square or equivalent restraint, verify opponent cannot cheaply remove restraint or bypass it; credit sound establishment or preservation of blockade.

**Active diagnostic or data route:** Choose stable blockade of passer and play against attempts to dislodge; include temporary blockade failures.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Harmless pawn, unstable blocker, piece merely ahead of pawn.

**Independent validation lead:** none. Defender can capture blocker with tempo and promote; no stable blockade credit.

### CG-11-22 — Color-complex exploitation

**Canonical FIRE:** Uses a cluster of meaningful weak squares of one color with appropriate pieces to create lasting pressure or entry.

**Canonical MUST NOT FIRE:** Single irrelevant square, bishop of matching color alone or squares adequately defensible.

**Build / operational definition (move; dependencies STRUCT,ACT,Q):** Identify connected cluster of relevant same-color weak squares (pawn-chase resistance plus viable access); prove appropriate piece maneuver/pressure uses cluster and yields lasting entry or restriction. Require at least two meaningful squares, coach-calibrate cluster definition.

**Active diagnostic or data route:** Identify color-complex weakness then choose piece route exploiting it; include inaccessible weak squares.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Single irrelevant square, color match alone, adequately defended squares.

**Independent validation lead:** none. Add effective pawn challenge or inaccessible entry; cluster exploitation must disappear.

### CG-11-23 — Centralization

**Canonical FIRE:** Moves piece toward effective central influence when it improves practical activity and safety.

**Canonical MUST NOT FIRE:** Center coordinates alone, unsafe central square or justified flank assignment.

**Build / operational definition (move; dependencies ACT,Q):** Measure move toward central influence via centre_control plus safe useful access/roles; require concrete activity gain without tactical or defensive concession. Compare to valid flank plans.

**Active diagnostic or data route:** Choose useful centralization vs equally sound edge placement; evaluate actual role, not coordinates alone.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Coordinates alone, unsafe center, vital flank duty.

**Independent validation lead:** none. Move knight to central square where it is lost; centralization credit must not fire.

### CG-11-24 — Strategic simplification

**Canonical FIRE:** Trades into a demonstrably favorable, more manageable position preserving important advantages.

**Canonical MUST NOT FIRE:** Trading automatically, giving up key advantage, forced exchange or reduction of material without strategic benefit.

**Build / operational definition (move+player; dependencies Q,DIFF,TB,H):** Trace voluntary trade sequence to stable resulting position; compare objectively preserved edge and human practical demands against sound nontrade alternatives; credit favorable manageable simplification with meaningful benefit. Use exact endgame outcome where supported.

**Active diagnostic or data route:** Choose exchange leading to favorable structure or ending and play resulting position; fewer pieces alone no credit.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Forced trade, fewer pieces but greater practical difficulty, lost advantage.

**Independent validation lead:** none. Trade into theoretical draw from won position; must not credit simplification.

### CG-11-25 — Positional deterioration

**Canonical FIRE:** A sequence of independently avoidable strategic concessions cumulatively worsens position without one tactical cause explaining it.

**Canonical MUST NOT FIRE:** One blunder and forced aftermath, noise in evaluation, or necessary concessions in a lost position.

**Build / operational definition (player; dependencies H,ACT,STRUCT,Q):** Identify sequence of independent strategic concessions with concrete role/structural mechanisms and stable quality losses; exclude one tactical cause and its forced aftermath. Aggregate cumulative deterioration within fixed episode window.

**Active diagnostic or data route:** Play reviewed quiet multi-move positions and identify preventable lasting concessions; separate single tactical collapse.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Single blunder, noise, necessary concessions in lost position.

**Independent validation lead:** none. Replace sequence with one tactical blunder plus forced moves; no positional deterioration episode.

### CG-13-01 — Attack preparation

**Canonical FIRE:** Improves necessary piece support, lines or king-target access before a sound attack becomes available.

**Canonical MUST NOT FIRE:** Generic development unrelated to attack, delay missing urgent tactic or decorative piece moves.

**Build / operational definition (move+player; dependencies TH,ACT,PLAN,Q,H):** Identify specific later sound attack and necessary support/line/access that was absent before preparatory move; verify move creates it and attack is sound under relevant defenses, without missing urgent tactic. Link preparation event to objective; no intent claim.

**Active diagnostic or data route:** Choose preparation step before attack; execute after support arrives; include immediately sound attack and unnecessary preparation controls.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Generic development, unrelated later attack, missed immediate win.

**Independent validation lead:** none. Same preparatory move with different unrelated attack later must not be credited.

### CG-13-02 — Attack timing

**Canonical FIRE:** Starts or continues attack at a moment when its concrete threats work and delay/haste matters.

**Canonical MUST NOT FIRE:** Attack merely present, forced check, or judging solely by final game result.

**Build / operational definition (move; dependencies TH,TACT,Q):** Compare immediate attack candidate with viable preparation/delay candidates; prove concrete attack payoff now and either delay loses opportunity or premature launch refuted; grade actual choice by timing consequence.

**Active diagnostic or data route:** Choose attack now or wait across matched ready/not-ready positions; verify timing-specific consequence.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Attack merely present, forced check, result-only assessment.

**Independent validation lead:** none. Both now and delayed routes preserve equivalent payoff; no timing fault.

### CG-13-03 — Attacking-piece coordination

**Canonical FIRE:** Multiple pieces contribute essential complementary threats, control or support in a sound attack.

**Canonical MUST NOT FIRE:** Pieces near king without actionable cooperation or a solo tactic.

**Build / operational definition (move; dependencies TH,ACT,TACT,Q):** Build attack proof graph linking each participating piece to necessary complementary role (checks, flight control, support, line opening); require at least two meaningful roles and sound attack.

**Active diagnostic or data route:** Select necessary attacking pieces/roles, then coordinate against real defense; compare coincidental piece proximity.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Proximity, redundant pieces, solo tactic.

**Independent validation lead:** none. Remove claimed extra piece's contribution in legal control; same payoff means role not necessary.

### CG-13-04 — King exposure exploitation

**Canonical FIRE:** Uses genuine weakness in enemy king safety through a sound concrete attack or material/mating gain.

**Canonical MUST NOT FIRE:** Exposed-looking king that is safe, irrelevant check or unsound sacrifice.

**Build / operational definition (move; dependencies TH,TACT,Q):** Identify actual king weakness (open approach, undefendable flight/entry square, missing shield) and verify sound attack exploits that exact weakness to material/mating gain. Use king_zone and opens_line_to_king as candidates.

**Active diagnostic or data route:** Exploit exposed king with verified material/mate consequence; compare exposed king where no sound exploitation exists.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Exposed-looking safe king, unrelated check, unsound attack.

**Independent validation lead:** exposedKing (proxy). Restore adequate defense while retaining exposed shape; no exploitation proof.

### CG-13-08 — Attack continuation

**Canonical FIRE:** After establishing a viable attack, selects a move preserving its meaningful threat or payoff.

**Canonical MUST NOT FIRE:** Switching to a stronger conversion, attack already neutralized or forced response.

**Build / operational definition (move+player; dependencies TH,TACT,H,Q):** Track established sound attack objective; after opponent response recompute its viability; grade next independent move for preserving payoff or stronger conversion; miss only if m avoidably loses viable attack.

**Active diagnostic or data route:** Continue established attack against changing defenses; accept sound transition if original attack no longer viable.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Already neutralized attack, stronger conversion, forced reply.

**Independent validation lead:** none. Opponent eliminates all sound attacking options; no continuation miss.

### CG-13-09 — Switching attack wings

**Canonical FIRE:** Transfers pressure to opposite wing when new weakness or defensive concentration makes it beneficial.

**Canonical MUST NOT FIRE:** Random change of target, abandoning decisive attack or forced relocation.

**Build / operational definition (player; dependencies TH,PLAN,H,Q):** Track meaningful pressure objective on one wing, compare changed defensive distribution/new weakness on opposite wing; require sound transfer that creates exploitable pressure while original attack no longer best/necessary.

**Active diagnostic or data route:** Play reviewed attack sequence where target or defenders change wings; select and execute justified switch, contrast needless switch.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Random switch, abandoning decisive attack, forced relocation.

**Independent validation lead:** none. Switch wing while original mate available and new attack unsound; no positive credit.

### CG-13-10 — Initiative maintenance

**Canonical FIRE:** Keeps concrete pressure or tempo advantage through sound moves when beneficial.

**Canonical MUST NOT FIRE:** Harmless checks, unnecessary aggression or correct decision to consolidate.

**Build / operational definition (move; dependencies TH,ACT,Q):** Reuse 11-18 proof of actionable pressure and constrained useful replies, specifically in attack episode; preserve benefit or convert soundly; shared witness, not independent corroboration.

**Active diagnostic or data route:** Maintain real initiative through sound threats or improvement; compare forced checks with no sustained pressure.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Harmless checks, correct consolidation.

**Independent validation lead:** none. Repeated checks permitting escape with no benefit must not earn initiative.

### CG-13-11 — Attacking with insufficient pieces

**Canonical FIRE:** Launches a refutable attack because necessary supporting resources are unavailable and sound preparation exists.

**Canonical MUST NOT FIRE:** Sound attack by few pieces, tactical mating combination or mere low attacker count.

**Build / operational definition (move; dependencies TH,TACT,PLAN,Q):** Identify attempted attack with legal refutation due to missing specific supporting role (defender removal, entry control, reinforcement); prove sound preparation alternative exists and would resolve missing role in viable attack plan. If only low attacker count, abstain.

**Active diagnostic or data route:** Choose preparation or attack in positions missing required support; prove refutation attributable to insufficient resources.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Sound few-piece attack, genuine mating combination, refutation unrelated to support.

**Independent validation lead:** none. Two-piece forced mate must never count insufficient attack resources.

### CG-13-12 — Overextension

**Canonical FIRE:** Pushes pieces/pawns beyond sustainable support, creating exploitable weaknesses or counterplay avoidably.

**Canonical MUST NOT FIRE:** Sound space gain, justified sacrifice or mere advanced piece position.

**Build / operational definition (move; dependencies STRUCT,ACT,TH,Q):** Detect advanced pawn/piece whose support or retreat becomes inadequate and creates specific exploitable hole, target or counterplay; verify actual cost vs safe alternative.

**Active diagnostic or data route:** Choose restrained or expansive move, verify actual structural or king weakness after overextension.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Sound space gain, justified sacrifice, advanced but supported piece.

**Independent validation lead:** none. Same advanced pawn supported with no actionable weakness must be negative.

### CG-13-13 — Missed breakthrough

**Canonical FIRE:** A concrete sound way to penetrate a defensive structure or open decisive lines is available but needlessly forgone.

**Canonical MUST NOT FIRE:** Speculative break, equivalent winning route or a line relying on opponent error.

**Build / operational definition (move; dependencies TH,TACT,STRUCT,Q):** Enumerate legal breaks/penetrating moves opening decisive line or target through existing defense; prove sound payoff against relevant defenses and miss only if actual move loses it without equivalent route.

**Active diagnostic or data route:** Find specific breakthrough with proved follow-up; include apparent gaps that cannot be exploited.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Speculative break, equal winning route, cooperation required.

**Independent validation lead:** clearance (proxy). Add defender that refutes candidate breakthrough; opportunity must disappear.

### CG-13-14 — Attack-to-endgame transition

**Canonical FIRE:** Uses attack to enter a favorable endgame when that secures advantage, or misses such conversion opportunity.

**Canonical MUST NOT FIRE:** Forced trade, lost attack with no favorable option or choosing another reliable win.

**Build / operational definition (move+player; dependencies TH,H,Q,TB):** From established attack identify voluntary exchange sequence into verified favorable ending; compare attack continuation and transition; credit chosen sound transition, miss only if actual choice sacrifices advantage despite reliable transition.

**Active diagnostic or data route:** Choose transition to favorable endgame instead of forcing attack; play resulting ending, accept equivalent sound attack.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Forced trade, lost attack with no good ending, alternate reliable win.

**Independent validation lead:** none. Trade into drawn ending while attack yields forced win; no positive credit.

### CG-13-15 — Failed mating attack

**Canonical FIRE:** Commits to an identifiable mating attack that is refuted or needlessly loses its payoff through a player choice.

**Canonical MUST NOT FIRE:** Sound attack converted to material, speculative pressure never claiming mate or opponent strong defense to an objectively sound move.

**Build / operational definition (player; dependencies MATE,TH,H,Q):** Track identifiable mating attack via proven mate threat or explicit submitted goal with concrete mechanism; detect refutation of unsound start or later discretionary loss of verified mating payoff; separately record sound material conversion.

**Active diagnostic or data route:** Play mating attack against relevant defense; distinguish refuted initial attack, later failure and valid transition.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Speculative pressure without mating claim, opponent sound defense to sound move, stronger conversion.

**Independent validation lead:** none. Same attack wins material soundly instead of mating; no failed-mate label unless objective actually lost avoidably.

### CG-13-17 — Defensive move recognition

**Canonical FIRE:** Finds a meaningful legal defense that prevents a concrete loss or reduces unavoidable harm.

**Canonical MUST NOT FIRE:** Any passive move, forced only legal move as diagnostic mastery or defense against nonexistent threat.

**Build / operational definition (move; dependencies TH,Q):** Require concrete loss/pressure and at least one meaningful legal defense; compare all sound/minimum-harm responses to actual m. Credit nonforced adequate defense; miss if preventable loss remains.

**Active diagnostic or data route:** Find adequate defense to concrete loss; include equivalent answers and stronger counterplay.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Forced only legal move, nonexistent threat, passive move alone.

**Independent validation lead:** defensiveMove. Non-obvious saving move outside top PV must be credited; only legal move ineligible as mastery.

### CG-13-18 — Defensive resource recognition

**Canonical FIRE:** Finds an active or non-obvious defensive mechanism that preserves chances in a genuinely difficult position.

**Canonical MUST NOT FIRE:** Routine obvious recapture, resource depending on weak reply or hopeless position.

**Build / operational definition (move+player; dependencies TH,TACT,DIFF,Q):** Require objectively difficult inferior/under-pressure position and independently established low-obviousness resource (active or surprising) that preserves prospects; prove against relevant defenses, credit actual choice.

**Active diagnostic or data route:** Find non-obvious active defensive resource in worse position; contrast unavoidable loss and superficial threats.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Routine recapture, cooperation-only resource, no viable resistance.

**Independent validation lead:** defensiveMove (proxy), quietMove (proxy). Ordinary recapture with same eval gain must not earn difficult resource credit.

### CG-13-20 — Defensive piece coordination

**Canonical FIRE:** Pieces jointly perform necessary defensive tasks without preventable overload or loss of activity.

**Canonical MUST NOT FIRE:** Many defenders near king but ineffective, redundant defense or no threat.

**Build / operational definition (move; dependencies TH,ACT,Q):** Construct threat-defense assignments; require two or more pieces contributing necessary complementary defense without avoidable overload, with sound continuation; detect harmful loss of coordination only with concrete threat witness.

**Active diagnostic or data route:** Choose pieces covering verified defensive roles; test overload and safe reassignment rather than raw defender count.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Many nearby defenders, redundant cover, absent threat.

**Independent validation lead:** none. Two defenders covering same harmless square must not qualify.

### CG-13-21 — Closing dangerous lines

**Canonical FIRE:** Soundly blocks or closes an actionable attacking line to reduce meaningful danger.

**Canonical MUST NOT FIRE:** Blocking harmless ray, self-pinning at greater cost or an unrelated pawn move.

**Build / operational definition (move; dependencies TH,TACT,Q):** Identify actionable slider ray or prospective entry line, compare before/after blockers and concrete threat; m soundly closes it and prevents significant consequence. Use blockers_between and opens_line_to_king to nominate.

**Active diagnostic or data route:** Close a verified dangerous line; test sound blocking, counterplay and harmless line controls.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Harmless ray, costly self-pin, unrelated move.

**Independent validation lead:** interference (different mechanism, proxy only). Blocked line that never threatens anything must not fire.

### CG-13-22 — Sacrifice refutation

**Canonical FIRE:** Finds a sound response disproving an opponent's voluntary unsound sacrifice.

**Canonical MUST NOT FIRE:** Accepting a sound sacrifice and surviving only by luck, declining when equivalent, or forced material gain unrelated to refutation.

**Build / operational definition (move; dependencies TACT,Q,OPP,H):** Replay opponent offer; verify voluntary unsound sacrifice against best defense (not just material count), identify refuting continuation or equivalent response; grade actual response with mechanism and soundness.

**Active diagnostic or data route:** Find concrete refutation of opponent sacrifice; include sound sacrifices that cannot safely be accepted.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Sound sacrifice, luck, unrelated forced gain.

**Independent validation lead:** defensiveMove (proxy). Sound sacrifice with attractive acceptance but forced loss must not be labeled refuted.

### CG-13-23 — Attack neutralization

**Canonical FIRE:** Eliminates or sufficiently reduces a genuine sustained attack while preserving viable position.

**Canonical MUST NOT FIRE:** Single check answered with threats remaining, attacker voluntarily abandons attack, or costly defense when better exists.

**Build / operational definition (player; dependencies TH,H,Q):** Track sustained attack as connected actionable threats across successive decisions; require defensive action removes/reduces all consequential residual threats and preserves viable prospects; distinguish attacker voluntary withdrawal from defender-created neutralization.

**Active diagnostic or data route:** Play from real sustained attack through neutralization; count successful defense only when threat is resolved or prospects preserved appropriately.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Only one check answered, residual threat, attacker abandons without defensive cause.

**Independent validation lead:** none. One blocked check followed by still-forced mate must not close episode as neutralized.

### CG-13-24 — Defensive flexibility

**Canonical FIRE:** Changes defensive approach appropriately when threats or resources change.

**Canonical MUST NOT FIRE:** Unnecessary switching, forced moves or sticking with still valid defense.

**Build / operational definition (player; dependencies TH,PLAN,H,Q):** Track defensive objective and sound response set; when new threat or changed resources make old defense inadequate, identify viable changed approach and credit if adopted; miss only if continuing old defense is avoidably harmful.

**Active diagnostic or data route:** Change defensive plan after a relevant opponent threat changes; contrast sound continuation of original defense.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Forced move, random switches, valid continued defense.

**Independent validation lead:** none. Same threat remains adequately handled by old approach; no demand to switch.

### CG-13-25 — Counterattack recognition

**Canonical FIRE:** Chooses or identifies sound counterplay that addresses or outweighs an actual threat.

**Canonical MUST NOT FIRE:** Irrelevant attack, unsafe counter-threat or position without meaningful pressure.

**Build / operational definition (move; dependencies TH,TACT,ACT,Q):** Require actual pressure and sound active counter-threat that neutralizes or outweighs it after relevant replies; compare to defensive alternatives and record threat mechanism.

**Active diagnostic or data route:** Find active counterattack answering or outweighing verified threat; compare unsound diversion.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Irrelevant counterattack, unsafe move, no pressure.

**Independent validation lead:** defensiveMove (proxy). Keep counterplay but remove original threat; no counterattack-response label.

### CG-13-26 — Unnecessary passive defense

**Canonical FIRE:** Chooses inferior passive defense where a sound active response or counterplay materially improves prospects.

**Canonical MUST NOT FIRE:** Sound consolidation, forced defense or marginal alternative.

**Build / operational definition (move; dependencies TH,ACT,Q):** Identify real pressure and candidate active sound defense; classify actual defensive move as inferior and materially more passive with specific lost activity/counterplay; require no compensating benefit.

**Active diagnostic or data route:** Choose active or passive defense with quality evidence; only avoidably inferior passive concession is fault.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Sound consolidation, forced defense, marginal difference.

**Independent validation lead:** none. Quiet defense equal to active move and simpler must not be a fault.

### CG-13-27 — Overdefending nonexistent threats

**Canonical FIRE:** Repeatedly spends moves or resources addressing threats that have no credible harmful continuation, incurring avoidable cost.

**Canonical MUST NOT FIRE:** Useful prophylaxis, real future danger or defensive move with independent benefit.

**Build / operational definition (player; dependencies TH,PLAN,H,Q):** Detect moves specifically adding defense to a candidate threat/target; require verified absence of credible harm across relevant plausible continuations plus inferior choice and no useful independent role; aggregate recurring eligible costly defenses. If intention unobserved describe move effect only.

**Active diagnostic or data route:** Mix positions with real and nonexistent threats; choose move; count wasted defense only with verified cost and safe alternative.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Useful prophylaxis, genuine future danger, independent benefit.

**Independent validation lead:** none. Threat not immediate but credible two-move plan must not count imaginary.

### CG-13-28 — Emergency defense

**Canonical FIRE:** Finds a precise resource when facing imminent substantial loss or mate and limited viable answers remain.

**Canonical MUST NOT FIRE:** Ordinary defense, forced hopeless move or no imminent threat.

**Build / operational definition (move; dependencies TH,MATE,Q):** Prove imminent substantial loss or forced mate, enumerate viable legal saving/minimum-harm responses; require limited nontrivial choices and concrete precise resource. Credit actual saving move; miss when avoidable consequence allowed.

**Active diagnostic or data route:** Find emergency resource to stop immediate mate or major loss; include multiple saving moves and unavoidable cases.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Ordinary defense, hopeless forced move, no imminent danger.

**Independent validation lead:** defensiveMove (proxy). Add several ordinary viable defenses or remove imminent threat; emergency classification must change.

### CG-13-29 — Transition into a defensible endgame

**Canonical FIRE:** Chooses a sound exchange/transition that removes attacking danger and retains a viable ending.

**Canonical MUST NOT FIRE:** Trading into a lost ending unnecessarily, forced transition or ending already defensible without it.

**Build / operational definition (move+player; dependencies TH,H,Q,TB):** Verify existing sustained attack and voluntary trade/transition removes attacking resources; adjudicate ending viability against relevant best play, compare alternatives. Credit choice if it preserves best attainable board outcome or practical chances with evidence.

**Active diagnostic or data route:** Choose exchange into defensible endgame under attack; play resulting position; verify actual prospects.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Forced trade, lost ending with saving alternative, already no danger.

**Independent validation lead:** none. Exact tablebase loss after trade when drawing alternative exists; no defensible-ending credit.

### CG-13-30 — Fortress recognition

**Canonical FIRE:** Recognizes a stable defensive arrangement that superior material cannot break under credible best play and preserves it.

**Canonical MUST NOT FIRE:** Temporary blockade, unproven draw based on shallow evaluation, or fortress broken by legal maneuver.

**Build / operational definition (move+player; dependencies TB,TH,H,Q):** Only prove fortress where exact supported outcome or reviewed exhaustive invariant establishes unbreakable defense and opponent cannot force progress, despite material edge; identify maintaining moves and verify m preserves arrangement. Outside proof domain report candidate/abstain, not exact draw.

**Active diagnostic or data route:** Reviewed fortress and near-fortress examples; choose defensive setup then play through probes; exact draw or engine stagnation alone not fortress proof.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Shallow flat eval, temporary blockade, legal breakthrough.

**Independent validation lead:** none. Known breakable fortress lookalike or exact win must refute; tablebase draw alone does not prove fortress mechanism.

### CG-20-05 — Missed forced win

**Canonical FIRE:** A verified winning continuation is available and player's move unnecessarily relinquishes win or meaningful decisive advantage.

**Canonical MUST NOT FIRE:** Unstable analysis, alternate reliable win, line depending on cooperation or deep mate shortcut missed while still winning.

**Build / operational definition (move; dependencies Q,MATE,TB):** Prove winning continuation using forced mate/exact WDL or explicitly distinguished stable decisive advantage; grade m that relinquishes established win/edge while viable alternative preserves it. Separate exact vs estimated evidence.

**Active diagnostic or data route:** Uncued verified forced-win positions plus equivalent winning alternatives; actual opportunity loss requires stronger proof than a shallow score.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Alternate win, shallow unstable evaluation, deep-mate shortcut missed.

**Independent validation lead:** mate/advantage/crushing (candidate positives). Longer winning mate or tablebase win after m must not be flagged loss of win.

### CG-20-06 — Allowed forced loss

**Canonical FIRE:** Choice gives opponent a verifiable decisive continuation when a viable alternative avoided it.

**Canonical MUST NOT FIRE:** Position already forced lost, speculative refutation or counting forced follow-ups again.

**Build / operational definition (move; dependencies Q,MATE,TB):** Prove position before m has viable nonlosing or materially better outcome; after m verify opponent decisive continuation and its attribution to m. Fire once at creating move; deduplicate forced follow-ups.

**Active diagnostic or data route:** Choose from positions with avoidable decisive opponent threat after tempting move; prove refutation, not game result.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Already lost, speculative line, forced aftermath.

**Independent validation lead:** none. Exact already-lost position or sole legal response must not produce new allowed-loss event.

### CG-20-11 — Repeated small inaccuracies

**Canonical FIRE:** Multiple independent avoidable modest errors cause cumulative meaningful deterioration within a defined episode.

**Canonical MUST NOT FIRE:** Noise, forced aftermath of a single blunder or negligible equivalent choices.

**Build / operational definition (player; dependencies H,Q):** Within predeclared window count distinct modest independently avoidable meaningful quality losses, excluding engine noise and major tactical episode; require cumulative stable degradation attributable to own choices. Proposed 3+ events over 8 independent choices, calibrate.

**Active diagnostic or data route:** Use coherent quiet sequences to test accumulating small avoidable losses; game pattern requires real sequence and independent errors.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** One blunder/forced aftermath, cosmetic losses.

**Independent validation lead:** none. One large loss split into repeated row tags must not create small-error episode.

### CG-20-12 — First-blunder timing

**Canonical FIRE:** Records earliest qualifying independent major error by player in a game, including phase and move.

**Canonical MUST NOT FIRE:** Forced loss classified as new blunder, no qualifying error or incomplete game prefix.

**Build / operational definition (player; dependencies H,Q):** Order complete game own decisions by ply, select first independently verified qualifying major avoidable error and return move/phase; if prefix missing report earliest observed only, not first.

**Active diagnostic or data route:** Replay actual game's first verified error and record timing; diagnostic replay can teach but cannot substitute for historical timing.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** No error, forced moves, incomplete prefix misrepresented.

**Independent validation lead:** none. Shuffle storage order or remove first segment; first-error claim must remain correct or abstain.

### CG-20-13 — Last-decisive-mistake timing

**Canonical FIRE:** Records last independent avoidable mistake that materially changes final recoverable board outcome, where supported.

**Canonical MUST NOT FIRE:** Last bad-looking move in already lost position, clock-only result or causal certainty where multiple alternatives unclear.

**Build / operational definition (player; dependencies H,Q,TB,OPP):** Track verified board outcome bands and recoveries through complete game; select last own avoidable choice crossing decisive outcome boundary that is not restored before termination; verify better option and exclude clock-only end. Label last observed decisive transition rather than sole cause.

**Active diagnostic or data route:** Find decisive swing in actual coherent game using verified outcome transitions; replay exercise explains mechanism, not historical result attribution.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Already lost, later cosmetic error, timeout, unclear attribution.

**Independent validation lead:** none. Player blunders, opponent restores draw, player blunders again: only second transition eligible as last.

### CG-20-14 — Consecutive mistake cluster

**Canonical FIRE:** Several independent meaningful avoidable errors occur over nearby player decisions while alternatives remain.

**Canonical MUST NOT FIRE:** Multiple tags on same move, forced replies or one tactic counted as cluster.

**Build / operational definition (player; dependencies H,Q):** Create chronological sequence of independent avoidable errors and cluster in fixed rolling decision window (initial 3 in 5 discretionary choices, calibrate). Deduplicate episodes; retain count and opportunities.

**Active diagnostic or data route:** Track real consecutive independent mistake events; controlled sequence may test quality under pressure but not establish historical cluster.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Multiple tags per move, forced replies, single combination.

**Independent validation lead:** none. Repeated copies of same error event cannot satisfy cluster.

### CG-20-15 — Recurring mistake signature

**Canonical FIRE:** Same causal chess mechanism appears in independent errors across different eligible positions/games.

**Canonical MUST NOT FIRE:** Same centipawn loss but different mechanism, duplicate game, or correlated tags treated as independent recurrence.

**Build / operational definition (player; dependencies H,TACT):** Group independently verified errors by causal mechanism fingerprint across distinct games/positions; count eligible occurrences and errors; require repeated evidence beyond sampling uncertainty.

**Active diagnostic or data route:** Novel variants of recurring proved mechanism; compare independent opportunities across games and tasks, deduplicate tags.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Same cp_loss, duplicate game, correlated labels.

**Independent validation lead:** none. Shuffle mechanisms while preserving eval losses; signature should disappear.

### CG-20-16 — Unpunished mistake

**Canonical FIRE:** Player makes a genuine avoidable error and opponent fails to exploit its specific available refutation at next meaningful chance.

**Canonical MUST NOT FIRE:** Sound move, impossible refutation or opponent chooses equally strong alternative exploitation.

**Build / operational definition (move+player; dependencies H,Q,OPP):** Verify own mistake and specific refutation available on next meaningful opponent turn; analyse actual opponent move against refutation alternatives from opponent perspective; fire unpunished only if opponent forfeits that payoff, including equal alternative exploitation as punished.

**Active diagnostic or data route:** Evaluate opponent actual reply after verified player error; private replay can assess exploitability but cannot establish actual opponent missed it.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** No actual opponent move, no refutation, equivalent punishment.

**Independent validation lead:** none. Opponent chooses different equally strong punishment: must not call unpunished.

### CG-20-17 — Lucky-win dependency

**Canonical FIRE:** Across wins, repeated reliance on opponents failing to exploit serious avoidable errors, compared with matched game context.

**Canonical MUST NOT FIRE:** Any comeback win, ordinary human imperfections, opponent deliberate practical choice or implying luck as sole cause.

**Build / operational definition (player; dependencies H,Q,OPP,AG):** Across completed wins count independent serious errors left unpunished (20-16) and whether game recovered through these missed punishments; compare matched wins by rating/time/difficulty and opportunity, report reliance association not luck causality.

**Active diagnostic or data route:** Compute actual wins containing independently verified unpunished errors; replay drills diagnose weakness, cannot prove luck or replace actual game outcomes.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Ordinary minor errors, sound practical risks, comeback due to own resource alone.

**Independent validation lead:** none. Wins with same errors all punished but later earned recovery must not raise missed-punishment rate.

### CG-20-19 — High-difficulty error

**Canonical FIRE:** Avoidable error in a decision independently shown to require difficult calculation/judgment relative to declared player/context standard.

**Canonical MUST NOT FIRE:** Large evaluation loss alone, easy hanging piece, or complexity asserted without evidence.

**Build / operational definition (move; dependencies Q,DIFF):** Require independently calibrated pre-move difficulty above declared reference band and actual meaningful avoidable error with viable alternative; emit high-difficulty error distinct from generic blunder.

**Active diagnostic or data route:** Mixed independently difficult and ordinary positions; classify errors by frozen pre-move difficulty, not resulting loss.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Large cp_loss as difficulty, simple hanging piece, missing calibration.

**Independent validation lead:** none. Hold pre-move position fixed and swap played moves; difficulty must remain invariant.

### CG-20-20 — Familiar-pattern mistake

**Canonical FIRE:** Misses a meaningful motif previously encountered or studied in functionally equivalent eligible circumstances.

**Canonical MUST NOT FIRE:** Different mechanism with same tag, no prior exposure evidence or substantially harder variant.

**Build / operational definition (player; dependencies H,AS,TACT,DIFF):** Require dated prior encounter/study with same proven mechanism in functionally equivalent opportunity; compare variant difficulty and independent current miss; emit familiar-pattern error, not forgetting unless delayed assessment supports it.

**Active diagnostic or data route:** Serve novel equivalent patterns after documented exposure; compare later real-game opportunities, exclude mere repeated diagram memory.

**Denominator:** For a move event: independently eligible opportunities, separately count evaluated, excluded and abstained; for player patterns: independent applicable opportunities/episodes in each matched cohort, not all moves. Finalize row-specific unit from the procedure above before promotion.

**Exclusion:** Same broad tag different mechanism, no exposure, much harder variation.

**Independent validation lead:** none. Replace prior motif by superficially similar different mechanism; familiarity claim must disappear.

## Group B

### CG-06-03 — Risk appetite

**Canonical FIRE:** Repeated preference for sound but practically volatile positions over comparable sound stable alternatives.

**Canonical MUST NOT FIRE:** Forced complications, blunders, or equating an engine evaluation swing with the player's willingness to risk.

**Build / operational definition (player; dependencies RISK,Q,AG):** When >=2 comparably sound alternatives have independently estimated different practical downside/volatility, record chosen higher-risk option and risk difference. Preference only if excess over matched peer/personal reference persists; report signed continuous preference.

**Active diagnostic or data route:** Offer equally sound high/low practical-risk options in mixed tasks; grade risk independently and capture voluntary choice before feedback.

**Denominator:** Independent discretionary risk-choice sets, weighted for available options; compare like rating/time/position.

**Exclusion:** Forced complications, unsound blunders, volatility measured after actual move.

**Independent validation lead:** none (no exact external theme for construct). Uniform choices among same sound options; high error rate alone must not produce preference.

### CG-06-04 — Risk aversion

**Canonical FIRE:** Repeated choice of sound lower-volatility options when comparable sound complications exist; weakness only if it incurs meaningful cost.

**Canonical MUST NOT FIRE:** Sound simplification when ahead, forced defense or absence of viable complex alternatives.

**Build / operational definition (player; dependencies RISK,Q,AG):** Mirror 06-03 for lower-risk choices. Report neutral preference separately from avoidable risk avoidance with independently established meaningful cost and alternative.

**Active diagnostic or data route:** Same matched risk bank with both viable paths; distinguish sound preference from cost-inducing avoidance; do not label sound simplification weakness.

**Denominator:** Comparable sound differing-risk sets; separate costly-choice denominator of opportunities with superior viable risk-taking option.

**Exclusion:** Sound simplification, forced defense, no viable alternatives.

**Independent validation lead:** none (no exact external theme for construct). Ahead actor simplifying soundly shows preference but never weakness.

### CG-06-09 — Queen dependency

**Canonical FIRE:** Comparable queenless positions show a sustained skill deficit beyond normal phase, difficulty and material effects.

**Canonical MUST NOT FIRE:** Queen trades only in lost positions, sparse queenless games or conflating all endgames with queenless play.

**Build / operational definition (player; dependencies H,DIFF,AG):** Compare meaningful avoidable error rate or expected-loss residual for queenless vs queen-present decisions matched by phase, material, position quality, clock and player rating. Fire sustained deficit only with overlap and uncertainty excluding practical null.

**Active diagnostic or data route:** Matched queenless and queen-present tasks of comparable phase/material/difficulty; compare game slices separately.

**Denominator:** Independent eligible decisions in both cohorts, grouped by game.

**Exclusion:** Queens traded only in lost positions, phase confounding, sparse queenless sample.

**Independent validation lead:** none (no exact external theme for construct). Equalize quality within matched strata; raw queenless deficit must disappear.

### CG-06-16 — Style adaptability

**Canonical FIRE:** Demonstrates sound changes of approach when position requirements change, across real opportunities to choose.

**Canonical MUST NOT FIRE:** Random variation in style, forced moves, or continuing a plan that remains appropriate.

**Build / operational definition (player; dependencies PLAN,ACT,H,Q):** At verified change of positional requirements, identify appropriate alternative approaches and viable old approach; measure sound adaptation only when change in approach is genuinely beneficial.

**Active diagnostic or data route:** Play positions whose requirements shift mid-sequence; grade appropriate adaptation not random style variation.

**Denominator:** Independent change-point episodes with discretionary viable adjustment; separate retained-valid-plan events.

**Exclusion:** Random style variation, forced moves, still-valid plan.

**Independent validation lead:** none (no exact external theme for construct). Changes without improvement must not count; correct continuation when plan still valid not failure.

### CG-15-01 — One-move calculation

**Canonical FIRE:** Correctly identifies immediate legal consequences in a controlled task or an eligible simple game decision.

**Canonical MUST NOT FIRE:** Forced move as proof of calculation, immediate attack that is harmless or unsupported claim of mental process.

**Build / operational definition (player; dependencies AS,TACT):** In controlled task ask move plus immediate consequence or opponent response; grade legal predicted consequence against exact board and verified relevant result. Game evidence supports execution only.

**Active diagnostic or data route:** Predict immediate legal consequence on board before reveal; score independent answer, not forced move.

**Denominator:** Unassisted first attempts on distinct nonforced one-move consequence tasks.

**Exclusion:** Forced move, harmless attacks, guessed cognition.

**Independent validation lead:** none (no exact external theme for construct). Correct move with incorrect predicted consequence must not receive full calculation credit.

### CG-15-02 — Two-move calculation

**Canonical FIRE:** Correctly resolves a short sequence requiring the player's next decision beyond opponent reply in an assessment or relevant tactic.

**Canonical MUST NOT FIRE:** Only immediate consequence, forced cleanup or opponent cooperation required.

**Build / operational definition (player; dependencies AS,TACT):** Ask player to submit own move, relevant reply and next own decision; grade against legal proof tree and accepted alternatives with consequence requiring second own move.

**Active diagnostic or data route:** Submit own move, opponent reply and next own choice before feedback; grade consequential branches.

**Denominator:** Independent verified two-move tasks with at least one meaningful follow-up choice.

**Exclusion:** Forced cleanup, one-move payoff, cooperative reply.

**Independent validation lead:** none (no exact external theme for construct). Player solves first move but loses continuation; full credit withheld.

### CG-15-03 — Deep calculation

**Canonical FIRE:** Successfully solves a verified longer branching sequence whose decisive consequence requires that depth.

**Canonical MUST NOT FIRE:** Lengthy forced recaptures, engine PV length alone, or correct move that may have been guessed.

**Build / operational definition (player; dependencies AS,TACT,DIFF):** Use verified deeper proof tree (start at >=3 consequential own decisions or equivalent branching depth, calibrated); require explicit submitted branches or continuation plus endpoint result, not initial move alone.

**Active diagnostic or data route:** Branching task bank with verified minimum decisive depth; submit lines against meaningful replies, no auto-generated responses before prediction.

**Denominator:** Independent depth-binned tasks with verified branching and consequential horizon.

**Exclusion:** Forced recaptures, PV length, lucky first move.

**Independent validation lead:** none (no exact external theme for construct). Append forced cleanup to shallow task; depth bin invariant. Wrong defense branch loses credit.

### CG-15-04 — Calculation accuracy

**Canonical FIRE:** In an explicit line submission, stated legal sequence and consequences withstand relevant opposition.

**Canonical MUST NOT FIRE:** Inferring exact calculated variation from played move or penalizing equally valid alternatives.

**Build / operational definition (player; dependencies AS,TACT,Q):** Grade explicitly submitted legal line and stated consequence against verified relevant opposition; count missing required branches separately from illegal moves and evaluation errors. Accept alternative sound lines.

**Active diagnostic or data route:** Submit legal line and intended outcome via board; verify defenses and acceptable alternatives independently.

**Denominator:** Completed independent line submissions with independently specified required responses; report per-line and per-decision accuracy.

**Exclusion:** PGN-inferred thought, equivalent alternate rejected.

**Independent validation lead:** none (no exact external theme for construct). Correct first move but illegal subsequent move must fail line grade; equivalent sound alternative passes.

### CG-15-05 — Calculation consistency

**Canonical FIRE:** Across independent choices in a combination or submitted line, maintains correct tactical reasoning and outcomes.

**Canonical MUST NOT FIRE:** Counting forced moves as evidence or treating opponent deviation as player's calculation error.

**Build / operational definition (player; dependencies AS,H,TACT):** In verified combination track each discretionary continuation and remaining proof; compute consistency of correct decisions across independent combinations, separate explicit reasoning from game execution proxy.

**Active diagnostic or data route:** Score each independent decision in submitted line and coherent combination; report consistency across branches, exclude forced steps.

**Denominator:** Independent decision nodes in eligible sequences, clustered by combination; also whole-combination completion rate.

**Exclusion:** Forced moves, opponent deviation invalidating original line.

**Independent validation lead:** none (no exact external theme for construct). Add forced moves: consistency unchanged. New defense must trigger reproof rather than penalty.

### CG-15-06 — Opponent best-response awareness

**Canonical FIRE:** Identifies relevant strong reply in assessment, or chooses a move robust to that reply in game.

**Canonical MUST NOT FIRE:** A correct move alone proves internal awareness; refutation outside declared difficulty or alternative sound reply.

**Build / operational definition (player; dependencies AS,TACT,Q):** Before feedback ask for opponent strongest relevant reply or one of verified equivalence set; grade submitted reply and consequences. Robust game choice separately recorded as robust execution.

**Active diagnostic or data route:** After candidate selection, predict strongest meaningful opposing reply without hint; accept equivalent defenses, separate game robustness.

**Denominator:** Independent tasks with meaningful distinct reply choices; game robust-choice denominator separate.

**Exclusion:** Correct own move alone proves awareness; unverified reply.

**Independent validation lead:** none (no exact external theme for construct). Correct own move plus misses strongest reply => robust move credit only, not awareness.

### CG-15-07 — Defensive resource oversight

**Canonical FIRE:** Chosen line fails to a specific available meaningful defensive resource that a viable alternative avoids.

**Canonical MUST NOT FIRE:** Imaginary defense, already unavoidable failure, or opponent chooses an inferior response without changing original soundness.

**Build / operational definition (player; dependencies AS,TACT,Q):** Identify chosen line refuted by specific legal defensive resource and alternative avoiding refutation; record missed resource explicitly when line is submitted, otherwise label move objectively vulnerable.

**Active diagnostic or data route:** Present candidate line that fails to a specific defensive resource; ask player to find resource and a robust alternative.

**Denominator:** Independent choices/line tasks where material defensive resource exists and is avoidable.

**Exclusion:** Imaginary defense, unavoidable failure, irrelevant opponent choice.

**Independent validation lead:** none (no exact external theme for construct). Replace defense with illegal or ineffective response; oversight label must disappear.

### CG-15-08 — Candidate move omission

**Canonical FIRE:** In explicit candidate-generation exercise, omits a materially relevant viable candidate despite task asking for it.

**Canonical MUST NOT FIRE:** Inferring candidates not considered from PGN, or omitting an equivalent redundant option.

**Build / operational definition (player; dependencies AS,Q):** Ask player to generate candidates before suggestions; independent reviewers group materially relevant viable moves by mechanism/equivalence; count essential candidate classes omitted, grade only within task time/instructions.

**Active diagnostic or data route:** Uncued candidate-generation task on interactive board, select all required distinct candidate classes; no provided list before submission.

**Denominator:** Required candidate classes across independently authored generation tasks; not all legal moves.

**Exclusion:** PGN inference, redundant equivalent move omitted.

**Independent validation lead:** none (no exact external theme for construct). Submit different move in same equivalence class; no omission. Omit distinct only-saving class => miss.

### CG-15-09 — Forcing-line calculation

**Canonical FIRE:** Accurately handles consequential checks, captures and threats through relevant defenses in test or game proxy.

**Canonical MUST NOT FIRE:** Blindly selecting forcing moves, long but forced sequence or refuted tactic.

**Build / operational definition (player; dependencies AS,TACT):** Use proof trees containing consequential checks/captures/threats; grade independently supplied forcing choices and relevant defenses, including nonforcing alternatives if equivalently valid.

**Active diagnostic or data route:** Submit consequential forcing line including opponent responses; mix refuted forcing options, quiet alternatives and forced cleanup controls.

**Denominator:** Independent forcing-line tasks or discretionary nodes; separate game proxy.

**Exclusion:** Checks for their own sake, forced cleanup, refuted line.

**Independent validation lead:** none (no exact external theme for construct). Actor always checks but loses payoff; no credit for forcing-line accuracy.

### CG-15-10 — Non-forcing-line calculation

**Canonical FIRE:** Recognizes a necessary quiet continuation and its concrete consequences in a relevant calculation task.

**Canonical MUST NOT FIRE:** A routine quiet move, an equivalent forcing line, or a move supported only by static preference.

**Build / operational definition (player; dependencies AS,TACT,Q):** Use task where verified decisive continuation includes necessary quiet move (no equivalent forcing route); require its selection and correct concrete consequence after defense.

**Active diagnostic or data route:** Calculate line with verified quiet key, predict decisive consequence; compare valid forcing alternatives.

**Denominator:** Independent quiet-key tasks with accepted alternatives.

**Exclusion:** Routine quiet move, equivalent forcing line, static preference.

**Independent validation lead:** none (no exact external theme for construct). Add equivalent forcing win; no required-quiet miss for choosing it.

### CG-15-11 — Variation branching

**Canonical FIRE:** Correctly accounts for multiple independently meaningful opponent replies in explicit analysis task.

**Canonical MUST NOT FIRE:** Only one forced line, listing irrelevant legal moves or inferring branches from chosen game move.

**Build / operational definition (player; dependencies AS,TACT):** Ask for continuations against >=2 distinct relevant opponent replies; independently grade each branch, requiring meaningful coverage of defenses instead of exhaustive legal enumeration.

**Active diagnostic or data route:** Submit separate continuations for multiple meaningful opponent replies; grade coverage, legality and outcome, no redundant branches.

**Denominator:** Relevant branch classes in independent explicit tasks; report complete-task rate too.

**Exclusion:** One forced line, irrelevant moves, assumed branches from PGN.

**Independent validation lead:** none (no exact external theme for construct). Actor solves first branch but fails second; partial not full branching credit.

### CG-15-12 — Visualization

**Canonical FIRE:** Accurately reconstructs piece locations or legal consequences after a hidden-board or line-following task.

**Canonical MUST NOT FIRE:** PGN accuracy alone, UI showing final board or task error unrelated to visualization.

**Build / operational definition (player; dependencies AS):** Show initial board, present sequence without showing final board, ask piece/square or legal consequence; verify exact board after legal replay. Capture task visibility and accessibility.

**Active diagnostic or data route:** Show start and notation sequence without updated board; reconstruct selected pieces/positions or identify consequences; ensure accessible notation practice.

**Denominator:** Independent hidden-board questions stratified by sequence length and piece count.

**Exclusion:** Final board visible, UI error, PGN accuracy.

**Independent validation lead:** none (no exact external theme for construct). Reveal final board => task ineligible for visualization; known exact replay grades answers.

### CG-15-13 — Calculation horizon

**Canonical FIRE:** Submitted calculation stops before a consequential reply changes its stated outcome, or game proxy shows repeat missed deep refutations at tested depth.

**Canonical MUST NOT FIRE:** A long engine line with no decisive change, unobserved thought, or adequate evaluation before line end.

**Build / operational definition (player; dependencies AS,TACT,DIFF):** On submitted line with asserted result, detect decisive legal reply beyond submitted horizon that reverses result; verify no adequate endpoint evaluation. Game proxy = repeated misses of verified deep refutations in matched opportunities, not mental stopping.

**Active diagnostic or data route:** Ask player to submit line and predicted final outcome; locate omitted consequential reply, distinguish stopping point from incorrect evaluation.

**Denominator:** Independent submitted lines with testable endpoint; separate game proxy denominator of depth-matched refutation opportunities.

**Exclusion:** Long PV without changed result, unobserved thoughts, adequate stop.

**Independent validation lead:** none (no exact external theme for construct). Add harmless forced cleanup only; horizon error must not rise.

### CG-15-14 — Wishful-thinking pattern

**Canonical FIRE:** Repeated choices work only if opponent makes an identifiable inferior reply, while robust alternatives exist.

**Canonical MUST NOT FIRE:** Practical risk in lost position, sound trap with viable fallback, or claims about intended reply without assessment.

**Build / operational definition (player; dependencies TACT,Q,AG,AS):** Find discretionary choices unsound against verified reply but successful against a plausible inferior one, with robust viable alternative. Aggregate repeat rate as cooperation-dependent choices; actual expected opponent reply requires explicit assessment.

**Active diagnostic or data route:** Compare attractive line needing opponent cooperation vs robust alternative; ask predicted defense, avoid claim about unreported intention.

**Denominator:** Independent decisions with both a robust and cooperation-dependent option; stratify difficulty and position state.

**Exclusion:** Lost-position practical risk, sound traps, no evidence of expected reply.

**Independent validation lead:** none (no exact external theme for construct). Sound trap with equal fallback and same tempting reply must stay negative.

### CG-15-15 — Move-order calculation

**Canonical FIRE:** Finds correct ordering of otherwise plausible moves where changing order yields materially different consequences.

**Canonical MUST NOT FIRE:** Transpositions with equivalent outcome, forced order with no independent choice or cosmetic sequence change.

**Build / operational definition (player; dependencies AS,TACT,Q):** Construct task containing same plausible move ideas in different legal orders; verify order materially changes result due to opponent resource; grade chosen order and mechanism, accept transpositions.

**Active diagnostic or data route:** Find correct order of plausible moves where order matters; compare equivalent transpositions and forced orders.

**Denominator:** Independent order-sensitive tasks with discretionary choice.

**Exclusion:** Forced order, equivalent transposition, cosmetic difference.

**Independent validation lead:** none (no exact external theme for construct). Both orders yield same verified result => remove from denominator.

### CG-15-16 — Intermediate-move awareness

**Canonical FIRE:** Recognizes a consequential unexpected move within a forcing sequence that changes expected outcome.

**Canonical MUST NOT FIRE:** Ordinary recapture, any intermediate check with no effect or equivalent line.

**Build / operational definition (player; dependencies AS,TACT):** Use actual forcing sequence with a consequential intermediate move changing expected result; grade identification/response under legal alternatives. Game proxy only observed selection.

**Active diagnostic or data route:** Find consequential in-between move within expected exchange or forcing line; prove difference from ordinary recapture.

**Denominator:** Independent opportunities for meaningful intermediate move; collapse shared combo.

**Exclusion:** Routine recapture, harmless check, equivalent line.

**Independent validation lead:** none (no exact external theme for construct). Same check without effect on outcome must not count as required intermediate move.

### CG-15-17 — Final-position evaluation

**Canonical FIRE:** In explicit calculation task, correctly evaluates the position reached at the end, including relevant threats and compensation.

**Canonical MUST NOT FIRE:** Correct line but no evaluation response, engine numerical match demanded unnecessarily or unresolved position.

**Build / operational definition (player; dependencies AS,Q):** After line submission ask resulting position category and main relevant factor (mate, material, compensation, threat); compare reviewed acceptable outcomes with uncertainty and exact proof where possible.

**Active diagnostic or data route:** After line submission, separately grade predicted final prospects and relevant reasons; accept categories instead of exact centipawns.

**Denominator:** Completed unassisted endpoint evaluation prompts with determinate reference.

**Exclusion:** Correct line without response, exact cp demanded, unresolved reference.

**Independent validation lead:** none (no exact external theme for construct). Correct sequence plus wrong outcome grade calculation separately from evaluation.

### CG-16-01 — Best-move selection

**Canonical FIRE:** Chooses a move within declared equivalence of strongest verified options at an eligible decision.

**Canonical MUST NOT FIRE:** Single exact engine top move required despite equivalent alternatives, forced move as skill evidence or unstable analysis.

**Build / operational definition (move+player; dependencies Q):** At discretionary position verify candidate values and strongest equivalence set; grade actual move as best-class if difference within declared numerical uncertainty/tolerance, not top rank alone.

**Active diagnostic or data route:** Uncued independent move selection on stable evaluated boards; accept strongest equivalent moves, exclude single legal choice.

**Denominator:** Independent decisions with >=2 legal moves and stable verified classification.

**Exclusion:** Forced move, unstable rank, equivalent alternative excluded.

**Independent validation lead:** none (no exact external theme for construct). Swap engine order of equivalent moves; result invariant.

### CG-16-02 — Good-move selection

**Canonical FIRE:** Chooses any sound continuation preserving practical and objective prospects within meaningful tolerance.

**Canonical MUST NOT FIRE:** Only engine rank, cosmetic centipawn gap or opponent's later error rescuing an unsound choice.

**Build / operational definition (move+player; dependencies Q,RISK):** Grade actual choice as sound if it preserves relevant board outcome and objective prospects within declared materiality band; practical assessment separate unless calibrated.

**Active diagnostic or data route:** Same bank with all sound alternatives accepted; distinguish good from exact best under stated tolerance.

**Denominator:** Independent assessable discretionary decisions, coverage reported.

**Exclusion:** Cosmetic cp gap, rescued by later opponent mistake.

**Independent validation lead:** none (no exact external theme for construct). Same sound value but lower engine rank must receive credit; genuine outcome downgrade must not.

### CG-16-03 — Only-move recognition

**Canonical FIRE:** Finds a unique move preserving relevant outcome when other legal meaningful choices materially worsen it.

**Canonical MUST NOT FIRE:** Only legal move, several equivalent moves, or tiny evaluation differences falsely implying uniqueness.

**Build / operational definition (move+player; dependencies Q,MATE,TB):** Enumerate all legal alternatives and establish exactly one preserves relevant outcome or material prospects; actual choice gets found/missed. If not all alternatives settled, uniqueness unknown.

**Active diagnostic or data route:** Test positions with exactly one verified outcome-preserving move among multiple legal meaningful options; exclude forced legal move.

**Denominator:** Independent unique-saving/winning choice opportunities with >=2 legal moves.

**Exclusion:** Only legal move, two equivalent answers, tiny gaps.

**Independent validation lead:** none (no exact external theme for construct). Add second sound alternative; must no longer classify only-move.

### CG-16-04 — Critical-decision recognition

**Canonical FIRE:** In assessment identifies a genuine high-impact decision, or game behavior allocates appropriate care and finds sound answer at such moment.

**Canonical MUST NOT FIRE:** Engine evaluation alone, forced moves, or claiming recognition solely from outcome.

**Build / operational definition (player; dependencies Q,DIFF,CLOCK,AS):** Define ex ante criticality by consequence spread among plausible candidates, separate difficulty. Ask identify high-impact moment or record appropriate effort plus sound choice conditional on clock and familiarity; distinguish direct recognition vs behavior proxy.

**Active diagnostic or data route:** Identify which of matched positions is high-impact or allocate limited thinking time across them before answering; compare game behavior separately.

**Denominator:** Verified consequential discretionary decisions; matched ordinary controls, direct tasks separately.

**Exclusion:** cp_loss-defined criticality, forced moves, success alone.

**Independent validation lead:** none (no exact external theme for construct). Keep B fixed and change actual move; criticality unchanged. Fast obvious saving move not automatically poor care.

### CG-16-05 — Practical decision-making

**Canonical FIRE:** Selects sound continuation with manageable concrete demands for player/context when viable alternatives exist.

**Canonical MUST NOT FIRE:** Simpler always better, inferior play justified merely as practical, or unvalidated human difficulty claim.

**Build / operational definition (player; dependencies Q,DIFF,RISK):** Within sound alternatives measure prospective human expected loss across relevant future decisions (fixed rating/reference clock); credit lower practical burden without objective concession when appropriate. Report practical choice, not motive.

**Active diagnostic or data route:** Compare sound alternatives with calibrated practical demands for reference skill; choose and play continuation, measure quality separately.

**Denominator:** Independent decisions with meaningful differences in validated human demands among sound candidates.

**Exclusion:** Simpler always better, inferior move excused, uncalibrated difficulty.

**Independent validation lead:** none (no exact external theme for construct). Where complex option has lower human error risk, simplistic rule must not prefer quiet automatically.

### CG-16-06 — Unnecessary complexity

**Canonical FIRE:** Chooses avoidably harder volatile line with no meaningful objective or practical gain and a reliable alternative exists.

**Canonical MUST NOT FIRE:** Necessary complication, sound equal style preference without cost, or longer engine PV alone.

**Build / operational definition (player; dependencies Q,DIFF,RISK):** Detect actual choice of higher validated practical burden with material expected downside and no compensating objective/practical gain when reliable sound alternative exists.

**Active diagnostic or data route:** Offer sound manageable and unnecessarily costly complicated choices; test actual downstream demands and exclude neutral style.

**Denominator:** Discretionary comparable alternatives with proven difference in practical burden.

**Exclusion:** Necessary complexity, neutral preference without cost, PV length.

**Independent validation lead:** none (no exact external theme for construct). Equally sound sharp preference without measured cost not a fault.

### CG-16-07 — Unnecessary passivity

**Canonical FIRE:** Concedes meaningful activity or pressure despite sound active alternative and no compensating benefit.

**Canonical MUST NOT FIRE:** Necessary defense, sound prophylaxis, equivalent quiet play or superficial lack of aggression.

**Build / operational definition (move+player; dependencies ACT,Q):** Define meaningful lost activity via useful role graph, active sound alternative, and actual inferior passive choice with no compensating benefit; return concrete lost role.

**Active diagnostic or data route:** Choose active/quiet/defensive options where avoidable passivity costs meaningful activity; include necessary defense and prophylaxis.

**Denominator:** Eligible decisions with sound active and passive alternatives including harmful passive choices.

**Exclusion:** Prophylaxis, forced defense, sound quiet play.

**Independent validation lead:** none (no exact external theme for construct). Quiet defensive move enabling counterplay must not be penalized for lack of threats.

### CG-16-08 — Position evaluation

**Canonical FIRE:** In explicit assessment, correctly identifies relative prospects and relevant reasons under actual position.

**Canonical MUST NOT FIRE:** Inferring evaluation from one game move, demanding exact centipawns, or unclear reference judgment.

**Build / operational definition (player; dependencies AS,Q):** Ask position verdict (better/equal/worse or winning/drawn/lost where exact) and relevant reason; grade against independently reviewed acceptable bands/reasons, separating result and reason.

**Active diagnostic or data route:** Choose side/degree of advantage then position-specific reason before feedback; stable independently reviewed reference.

**Denominator:** Independent explicit position evaluation items with stable reference.

**Exclusion:** PGN guess, exact cp requirement, unclear reference.

**Independent validation lead:** none (no exact external theme for construct). Two defensible evaluations on borderline position accepted or item excluded; no single engine-rank forcing.

### CG-16-09 — Material evaluation

**Canonical FIRE:** Correctly judges material balance and its relevance to the actual position in assessment or consequential exchange.

**Canonical MUST NOT FIRE:** Raw point count overriding mate, promotion or compensation; forced trade as proof.

**Build / operational definition (player; dependencies AS,ACT,Q):** Ask material inventory and actual consequence of imbalance or trade; grade both count and contextual judgment (mate/promotion/compensation) against reviewed alternatives; game proxy exchange judgment separate.

**Active diagnostic or data route:** Assess material and relevance to prospects separately, including compensation and mate counterexamples.

**Denominator:** Independent assessment positions with material relevance; verified discretionary exchange opportunities separately.

**Exclusion:** Raw count overriding mate, forced trade.

**Independent validation lead:** none (no exact external theme for construct). Material-up but forced mated actor selecting winning verdict fails contextual grade despite correct count.

### CG-16-10 — Compensation evaluation

**Canonical FIRE:** Correctly identifies whether activity, structure, initiative or tactics justify material investment in a tested decision.

**Canonical MUST NOT FIRE:** Material deficit alone, speculative compensation without support or outcome based on opponent mistake.

**Build / operational definition (player; dependencies AS,ACT,Q):** For material investment task ask whether compensation is adequate and identify mechanism; judge using proof/independent reviewer, label game move as demonstrated sound sacrifice only, not private evaluation.

**Active diagnostic or data route:** Judge material investment with independently reviewed compensation and optional line; compare refuted sacrifice.

**Denominator:** Independent compensation assessments or consequential choices with known alternatives, reported separately.

**Exclusion:** Speculative unsupported claim, material deficit alone, opponent gifts.

**Independent validation lead:** none (no exact external theme for construct). Same deficit with no credible compensation must not receive positive credit.

### CG-16-11 — Imbalance evaluation

**Canonical FIRE:** Correctly assesses competing material, activity, space or king-safety factors and their practical relevance.

**Canonical MUST NOT FIRE:** Listing imbalances without judgment, generic material count or a single move proving awareness.

**Build / operational definition (player; dependencies AS,ACT,STRUCT,Q):** Ask relative prospects and select or generate key competing factors; require correct tradeoff, not list of features; verify accepted explanations independently.

**Active diagnostic or data route:** Select most relevant competing imbalances then judge prospects and a sound move; generic feature listing insufficient.

**Denominator:** Independent imbalance tasks with at least two relevant competing factors.

**Exclusion:** Listing facts without weighing, raw material, single PGN move.

**Independent validation lead:** none (no exact external theme for construct). Correct factor list but wrong comparative judgment yields partial not full credit.

### CG-16-12 — Exchange judgment

**Canonical FIRE:** Chooses/avoids exchange based on meaningful resulting material, structure, activity or ending outcome.

**Canonical MUST NOT FIRE:** Nominal equal-value trade alone, forced recapture or equivalent options.

**Build / operational definition (move+player; dependencies Q,STRUCT,ACT,TB):** Compare voluntary exchange and refusal candidates to stable endpoint; identify outcome/role/structure difference that matters and grade actual choice. Direct understanding only via assessment.

**Active diagnostic or data route:** Choose trade or maintain tension and evaluate resulting structure/ending; accept sound alternative exchanges.

**Denominator:** Independent meaningful trade-choice sets with sound alternatives.

**Exclusion:** Forced recapture, nominal equality, equivalent options.

**Independent validation lead:** none (no exact external theme for construct). Equal material trade causing provable loss vs keep alternative must be failure; sound equal trade no penalty.

### CG-16-13 — Long-term judgment

**Canonical FIRE:** Selects a sound decision whose lasting strategic consequences are demonstrably favorable compared with alternatives.

**Canonical MUST NOT FIRE:** Unverifiable future intentions, short-term engine preference or tactical payoff alone.

**Build / operational definition (player; dependencies PLAN,ACT,STRUCT,Q):** Identify independently reviewed durable strategic benefit (stable weak square, role, favorable ending) after candidate, persisting through credible responses; compare alternatives; distinguish tactical wins from long-term judgment.

**Active diagnostic or data route:** Select long-term strategic choice and play out short reviewed branches with persistent feature change; exclude pure immediate tactics.

**Denominator:** Discretionary choices with demonstrably different lasting consequences; validated tasks when game evidence uncertain.

**Exclusion:** Future intent, shallow eval preference, tactical payoff only.

**Independent validation lead:** none (no exact external theme for construct). Short-lived gain disappears under best defense; no long-term benefit credit.

### CG-16-14 — Short-term temptation

**Canonical FIRE:** Takes immediate apparent benefit at identifiable larger future cost when a sound alternative exists.

**Canonical MUST NOT FIRE:** Sound tactical gain, necessary practical risk or unrelated later mistake.

**Build / operational definition (move+player; dependencies Q,TACT,PLAN):** Identify actual immediate benefit (material/tempo/threat) and larger verified downstream cost linked to same decision, with superior viable alternative. Record observed short-term tradeoff, not intention.

**Active diagnostic or data route:** Test tempting immediate gain with verified later cost vs safe alternative; identify the consequence before feedback optionally.

**Denominator:** Independent choice sets with tempting immediate benefit and credible longer-term downside.

**Exclusion:** Sound tactical gain, necessary risk, unrelated later mistake.

**Independent validation lead:** none (no exact external theme for construct). Same immediate capture followed by unrelated blunder must not be temptation failure.

### CG-16-15 — Risk-reward judgment

**Canonical FIRE:** Chooses risk proportional to real position needs and available sound alternatives, or needlessly takes/avoids costly risk.

**Canonical MUST NOT FIRE:** Treating all sacrifices as risky, forcing complications in lost position as errors or equating variance with bad judgment.

**Build / operational definition (player; dependencies RISK,Q,DIFF):** Compare alternative objective outcomes and calibrated practical upside/downside relative to current state. Credit appropriate risk; flag only demonstrated avoidable cost of excess or insufficient risk, not neutral variance.

**Active diagnostic or data route:** Select context-appropriate practical risk among viable alternatives in winning, balanced and inferior positions; neutral preference is not fault.

**Denominator:** Independent decisions with materially different risk tradeoffs and viable alternatives, stratified by winning/losing state.

**Exclusion:** All sacrifices risky, necessary complications, variance alone.

**Independent validation lead:** none (no exact external theme for construct). Losing actor with only credible counterplay must not be flagged excessive risk.

### CG-16-16 — Threat prioritization

**Canonical FIRE:** When multiple threats matter, resolves the most consequential or finds a move addressing both without worse concession.

**Canonical MUST NOT FIRE:** Harmless threat, no viable answer or sound counterattack that overrides urgency.

**Build / operational definition (move+player; dependencies TH,Q):** Enumerate independent consequential threats, rank by verified loss and urgency; grade move that resolves all or optimally prioritizes with viable alternative, accounting for superior counterplay.

**Active diagnostic or data route:** Prioritize verified threats and choose adequate response; accept counterattack or handling both.

**Denominator:** Independent multiple-threat choice sets with viable resolution.

**Exclusion:** Duplicate threat, harmless attack, unavoidable loss.

**Independent validation lead:** none (no exact external theme for construct). Move counter-mates before losing queen; correct priority, not threat neglect.

### CG-16-17 — Defensive urgency

**Canonical FIRE:** Distinguishes immediate actionable danger from slower concerns in a tested decision; acts in time when possible.

**Canonical MUST NOT FIRE:** Every check urgent beyond legal response, generic prophylaxis or unavoidable danger.

**Build / operational definition (move+player; dependencies TH,Q,AS):** Separate imminent proof (next-turn or short forced loss) from slower viable plans; grade adequate response when immediate cost avoidable. In tasks ask urgency explicitly; in games observe response only.

**Active diagnostic or data route:** Distinguish immediate danger from slower concern and choose sound response; use matched harmless-threat controls.

**Denominator:** Independent urgent-threat decisions with meaningful choice; include slower-control tasks.

**Exclusion:** Every check deemed severe, generic prophylaxis, inevitable loss.

**Independent validation lead:** none (no exact external theme for construct). Harmless check with several safe responses not high-urgency diagnostic event.

### CG-16-18 — Winning-position judgment

**Canonical FIRE:** Chooses reliable sound conversion in a demonstrated winning position, or avoidably jeopardizes win.

**Canonical MUST NOT FIRE:** Equivalent winning line, unclear advantage or mere slow conversion.

**Build / operational definition (move+player; dependencies Q,TB,RISK):** From verified won or stable winning band, compare choice's outcome preservation and practical reliability; credit reliable sound routes, flag avoidable meaningful jeopardy; separate exact from estimated.

**Active diagnostic or data route:** Choose and play reliable winning continuation from stable wins; accept equivalent wins and avoid penalizing slow sound play.

**Denominator:** Independent discretionary winning-state decisions, matched difficulty.

**Exclusion:** Equivalent win, unclear edge, merely slow conversion.

**Independent validation lead:** none (no exact external theme for construct). Long but exact winning line preserves credit; drawn alternative from win fails.

### CG-16-19 — Losing-position judgment

**Canonical FIRE:** In genuinely inferior position, chooses soundest available resistance or creates credible practical chances.

**Canonical MUST NOT FIRE:** Forced loss with no choices, speculative bad move worsening defensible position or opponent gifts alone.

**Build / operational definition (move+player; dependencies Q,TB,RISK):** In genuine inferior state with discretionary resistance compare best attainable objective result and calibrated practical recovery chances; credit credible sound resistance, avoid equating opponent gift with own skill.

**Active diagnostic or data route:** Choose defensible resistance or credible practical resource from inferior positions; distinguish opponent gift and forced loss.

**Denominator:** Independent inferior-state decisions with viable variation in resistance.

**Exclusion:** Forced loss no choice, reckless loss of draw, gift alone.

**Independent validation lead:** none (no exact external theme for construct). Only route to exact draw must score above unsound speculative attack.

### CG-16-20 — Equal-position judgment

**Canonical FIRE:** Maintains balanced prospects or sound practical chances when a meaningful choice exists.

**Canonical MUST NOT FIRE:** Tiny fluctuations, accepting sound imbalance or position not demonstrably balanced.

**Build / operational definition (move+player; dependencies Q,RISK):** In independently established balanced band, grade discretionary sound options retaining prospects; allow sound imbalances, flag only meaningful avoidable deterioration.

**Active diagnostic or data route:** Choose sound balanced-position continuation from stable equal starts; allow viable imbalance and exclude tiny fluctuations.

**Denominator:** Independent balanced discretionary positions with stable evaluations.

**Exclusion:** Tiny fluctuations, sound imbalance, uncertain state.

**Independent validation lead:** none (no exact external theme for construct). Two very different but equal moves must both pass.

### CG-17-01 — Strategic plan formation

**Canonical FIRE:** In explicit assessment identifies a coherent viable objective and means to pursue it in the given structure.

**Canonical MUST NOT FIRE:** Generic advice, vague intent, or assuming a plan from single move.

**Build / operational definition (player; dependencies AS,PLAN):** In explicit task ask objective plus implementing means, e.g. tap target/role then play first step; grade against independent viable objective-action graph incl alternative plans; prompted selection and free generation separate.

**Active diagnostic or data route:** Select strategic objective and first sound action from reviewed position; optional independent explanation, selected reason is recognition.

**Denominator:** Independent representative strategic plan tasks.

**Exclusion:** Generic advice, vague intent, one game move.

**Independent validation lead:** none (no exact external theme for construct). Select correct objective but incompatible move => partial, no coherent-plan credit.

### CG-17-02 — Plan consistency

**Canonical FIRE:** A sequence of independent sound moves advances the same identifiable useful objective while it remains viable.

**Canonical MUST NOT FIRE:** Forced sequence, repetition without progress or rigidly pursuing outdated objective.

**Build / operational definition (player; dependencies PLAN,H,Q):** Track objective ID and subgoal path across independent player moves; require verified progress or maintenance at >=2 meaningful choices (initial design), objective remains viable. Count transitions that advance viable graph; ambiguous objectives unknown.

**Active diagnostic or data route:** Play several independent moves advancing same valid objective against changing opponent replies; measure observable objective alignment only.

**Denominator:** Independent objective episodes with >=2 discretionary decisions and stable viability.

**Exclusion:** Forced sequence, aimless repetition, outdated objective.

**Independent validation lead:** none (no exact external theme for construct). Same target with no measurable progress must not automatically pass.

### CG-17-03 — Plan execution

**Canonical FIRE:** A coherent plan reaches its meaningful strategic objective through sound choices, or fails through a preventable omission.

**Canonical MUST NOT FIRE:** Opponent gift alone, tactical change invalidating plan or unattested private intention.

**Build / operational definition (player; dependencies PLAN,H,Q):** Establish explicit or observable objective with completion predicate, follow until achieved, invalidated or abandoned; credit achievement with player-contributed progress, failure only when viable missing step causally prevents completion.

**Active diagnostic or data route:** Select viable goal and play through intermediate steps to completion; distinguish preventable omission and opponent invalidation.

**Denominator:** Independent viable plan episodes with observable terminal status; censor incomplete/invalidated episodes.

**Exclusion:** Gift alone, tactical change, inferred private intention.

**Independent validation lead:** none (no exact external theme for construct). Opponent gives target for free without contributing plan moves; no execution credit.

### CG-17-04 — Plan adjustment

**Canonical FIRE:** Changes approach soundly in response to a relevant new threat, structure or opportunity.

**Canonical MUST NOT FIRE:** Random change, unnecessary abandonment or forced move with no choice.

**Build / operational definition (player; dependencies PLAN,TH,H,Q):** At verified change point compare old graph viability and newly viable objective; credit discretionary sound switch when improves response; record change trigger.

**Active diagnostic or data route:** Introduce meaningful new threat/structure/option in coherent mini-game; choose revised sound objective or justified continuation.

**Denominator:** Independent changed-circumstance episodes with viable adjustment.

**Exclusion:** Random switching, needless abandonment, forced move.

**Independent validation lead:** none (no exact external theme for construct). Old plan remains sound after superficial change => no required adjustment.

### CG-17-05 — Plan rigidity

**Canonical FIRE:** Continues a previously viable but now inferior objective after observable circumstances change, despite sound adjustment.

**Canonical MUST NOT FIRE:** Continuing a valid plan, forced continuation or unsupported attribution of intention.

**Build / operational definition (player; dependencies PLAN,H,Q):** Identify formerly viable objective now objectively inferior after change; detect continued action serving old graph with avoidable meaningful cost despite viable adjustment.

**Active diagnostic or data route:** Show old plan no longer viable and sound alternative; grade persisting with avoidably harmful approach, not private intent.

**Denominator:** Independent changed circumstances with old objective invalid and sound alternative; count episodes not repeated moves.

**Exclusion:** Valid continuation, forced choice, unsupported mental intent.

**Independent validation lead:** none (no exact external theme for construct). Same repeated target but still viable must stay negative.

### CG-17-06 — Weakness identification

**Canonical FIRE:** Identifies an actual exploitable structural, square or piece weakness in a task or chooses a move targeting it effectively.

**Canonical MUST NOT FIRE:** Any isolated pawn or undefended square regardless of exploitability; PGN cannot prove explicit recognition.

**Build / operational definition (move+player; dependencies AS,ACT,STRUCT,Q):** Define weakness as target with credible sound access/exploitation; in task ask identify target plus mechanism, in game record effective targeting only. Independently verify target not just static trait.

**Active diagnostic or data route:** Tap exploitable weakness and choose first sound action; include cosmetic weaknesses without access.

**Denominator:** Independent tasks/decisions with actionable weakness and viable choices, separate direct and proxy.

**Exclusion:** Any isolated pawn, defended inaccessible square, PGN mind-reading.

**Independent validation lead:** none (no exact external theme for construct). Isolated pawn impossible to exploit must not be reference weakness.

### CG-17-07 — Weakness targeting

**Canonical FIRE:** Directs relevant resources toward an existing exploitable weakness and creates meaningful pressure.

**Canonical MUST NOT FIRE:** Attacking well-defended harmless target, irrelevant maneuver or more urgent threat ignored.

**Build / operational definition (move+player; dependencies PLAN,ACT,Q):** Given verified exploitable target, identify action adding meaningful threat/access or improving attack-defense relation soundly; track sustained progress toward target.

**Active diagnostic or data route:** Build pressure on verified target through useful moves; require measurable progress not repeated targeting alone.

**Denominator:** Independent decisions where genuine targeting resource exists.

**Exclusion:** Harmless defended target, irrelevant maneuver, urgent danger ignored.

**Independent validation lead:** none (no exact external theme for construct). Adding redundant attacker with no change in pressure must not earn credit.

### CG-17-08 — Two-weakness principle

**Canonical FIRE:** Creates or exploits a second distinct target that stretches defense when first target alone is insufficient.

**Canonical MUST NOT FIRE:** Two weaknesses merely present, second target irrelevant, or first already yields forced win.

**Build / operational definition (player; dependencies PLAN,ACT,H,Q):** Prove first target alone held, second independent weakness available; show sound pressure on second forces defender tradeoff or frees first target, with meaningful gain. Link resources to both objectives.

**Active diagnostic or data route:** Defender can hold one weakness; choose second viable target and play out stretching defense; compare gratuitous attacks.

**Denominator:** Independent episodes where initial pressure insufficient and second target can stretch defense.

**Exclusion:** Two static weaknesses, irrelevant second, first already wins.

**Independent validation lead:** none (no exact external theme for construct). If same defender can cover both at no cost, no two-weakness mechanism.

### CG-17-09 — Improving-move recognition

**Canonical FIRE:** Finds a sound quiet improvement in activity, structure or prophylaxis when no urgent tactic dictates play.

**Canonical MUST NOT FIRE:** Any quiet move, equivalent forcing solution or insignificant engine preference.

**Build / operational definition (move+player; dependencies ACT,PLAN,TH,Q):** In nonurgent position identify quiet sound meaningful activity/structure/prophylaxis improvement, accept all valid approaches; miss only if actual move loses meaningful opportunity, not equivalent forcing choice.

**Active diagnostic or data route:** Uncued quiet improving positions with no urgent threat; accept multiple sound improvements, include forced defense controls.

**Denominator:** Independent nonurgent discretionary positions with reviewed improvement options.

**Exclusion:** Any quiet move, equivalent forcing solution, noise.

**Independent validation lead:** none (no exact external theme for construct). Quiet waiting move with no useful effect must not earn improvement credit.

### CG-17-11 — Attack-to-defense switching

**Canonical FIRE:** When real opponent danger supersedes attack, changes priorities soundly to prevent loss.

**Canonical MUST NOT FIRE:** Abandoning sound attack that resolves danger, forced reply only or harmless threats.

**Build / operational definition (player; dependencies PLAN,TH,H,Q):** At transition from viable own attack to urgent real enemy danger, find defensive or counterattacking alternatives that avert loss; credit discretionary change in priority if needed, record forced cases separately.

**Active diagnostic or data route:** Play attack-to-defense shift when concrete opposing danger emerges; accept sound counterattack where it resolves threat.

**Denominator:** Independent attack episodes with changed urgent threat and sound choice.

**Exclusion:** Sound attack that answers danger, forced response, harmless threat.

**Independent validation lead:** none (no exact external theme for construct). Counterattack that mates first is valid priority, not refusal to defend.

### CG-17-12 — Defense-to-attack switching

**Canonical FIRE:** After pressure eases or a credible counterattack becomes available, adopts sound active play when it improves chances.

**Canonical MUST NOT FIRE:** Unsound premature counterattack, necessary continued defense or mere check.

**Build / operational definition (player; dependencies PLAN,TH,ACT,H,Q):** After verified danger reduced or credible active resource appears, compare sound continued defense with beneficial active option; credit discretionary active switch when improves prospects.

**Active diagnostic or data route:** Play defense-to-attack shift when threat resolves and active opportunity appears; sound continued defense not fault unless cost.

**Denominator:** Independent defensive episodes with viable beneficial counterplay.

**Exclusion:** Premature attack, necessary defense, mere check.

**Independent validation lead:** none (no exact external theme for construct). Pressure not yet removed and active move loses => no adaptation credit.

### CG-17-13 — Structural adaptability

**Canonical FIRE:** Changes piece placement or plan appropriately after a material pawn-structure change.

**Canonical MUST NOT FIRE:** Any pawn move, unchanged strategic needs or forced response.

**Build / operational definition (player; dependencies STRUCT,PLAN,H,Q):** Identify consequential pawn structure change via before/after class and role graph; require change in viable piece jobs/objectives; grade sound repositioning or revised plan over next discretionary window.

**Active diagnostic or data route:** Introduce verified pawn structure change; choose and execute new piece roles or break appropriate to resulting structure.

**Denominator:** Independent structure-change episodes requiring adaptation; predeclare window (start 3 independent moves).

**Exclusion:** Any pawn move, unchanged needs, forced response.

**Independent validation lead:** none (no exact external theme for construct). Pawn exchange leaving strategic requirements unchanged not an adjustment opportunity.

### CG-17-14 — Material adaptability

**Canonical FIRE:** Adapts play to changed material composition, including new piece roles or endgame plans when consequential.

**Canonical MUST NOT FIRE:** Routine recapture, irrelevant exchange or strategy unchanged for good reason.

**Build / operational definition (player; dependencies PLAN,ACT,H,Q,TB):** On consequential material composition transition, identify changed role/endgame demands; grade discretionary moves serving appropriate new objective, accept continued strategy if still viable.

**Active diagnostic or data route:** Introduce coherent material change via exchange; choose adjusted roles and strategy, verify benefit.

**Denominator:** Independent material-change episodes with reviewed changed demands.

**Exclusion:** Routine recapture, irrelevant exchange, unchanged appropriate strategy.

**Independent validation lead:** none (no exact external theme for construct). Exchange does not change useful plan => no adaptation requirement.

### CG-17-15 — Unfamiliar-position adaptability

**Canonical FIRE:** Maintains sound independent decision quality in demonstrably unfamiliar positions relative to comparable familiar ones.

**Canonical MUST NOT FIRE:** Unknown repertoire labeled unfamiliar, forced moves or differences in position difficulty.

**Build / operational definition (player; dependencies OPEN,H,DIFF,AG):** Define unfamiliar by prior tracked position/repertoire exposure before game, not unknown subjective prep; compare sound decision rate and loss residual in unfamiliar vs matched familiar choices, state exposure scope.

**Active diagnostic or data route:** Use never-seen position families based on documented exposure, match difficulty to familiar items; unknown prior external exposure recorded.

**Denominator:** Independent discretionary decisions in both cohorts with difficulty/clock overlap.

**Exclusion:** Unknown history called unfamiliar, forced moves, harder novel positions.

**Independent validation lead:** none (no exact external theme for construct). Equal quality within difficulty strata must remove apparent unfamiliarity deficit.

### CG-24-01 — Self-evaluation accuracy

**Canonical FIRE:** Player's explicit performance assessment aligns or conflicts with verified relevant game evidence.

**Canonical MUST NOT FIRE:** Inferring self-assessment from game result or penalizing reasonable qualitative uncertainty.

**Build / operational definition (player; dependencies AS,AG):** Before review ask player estimate game performance or phase-specific quality in explicit bands, compare to verified matched evidence and uncertainty; grade overlap/calibration, not emotion.

**Active diagnostic or data route:** Before showing game analysis, player rates quality and identifies key phase; compare with verified review and record uncertainty.

**Denominator:** Independent self-evaluation prompts with reliable reference and same target scale.

**Exclusion:** Game result alone, reasonable uncertainty, unsupported benchmark.

**Independent validation lead:** none (no exact external theme for construct). Accurate low confidence interval overlapping evidence should not be scored wrong.

### CG-24-02 — Confidence calibration

**Canonical FIRE:** Explicit confidence judgments track actual correctness over sufficiently many independent tested decisions.

**Canonical MUST NOT FIRE:** Clock speed as confidence, one response or unrecorded confidence.

**Build / operational definition (player; dependencies AS,AG):** Capture probability of correctness before feedback; compare first-attempt binary correctness with stated probabilities via Brier score and signed calibration gap by confidence bin, with uncertainty.

**Active diagnostic or data route:** Capture numeric confidence before feedback on independently graded novel moves; estimate calibration across many tasks, not one response.

**Denominator:** Independent graded decisions with pre-feedback numeric confidence, group by task difficulty; skip missing.

**Exclusion:** Speed as confidence, single response, post-feedback rating.

**Independent validation lead:** none (no exact external theme for construct). Synthetic 80% confidence/80% observed calibration should beat 90%/40%; change confidence only, correctness unchanged.

### CG-24-03 — Strength awareness

**Canonical FIRE:** Player explicitly identifies strengths that are supported by reliable skill evidence.

**Canonical MUST NOT FIRE:** Guessing player belief, unsupported strength benchmark or vague self-description.

**Build / operational definition (player; dependencies AS,AG):** Ask player select strongest skills from defined list before showing profile; compare selected categories with opportunity-adjusted validated peer/personal benchmark and credible intervals; record supported, contradicted, unknown.

**Active diagnostic or data route:** Ask player to select claimed strengths before showing profile; compare with validated skill benchmarks and allow unknowns.

**Denominator:** Independent self-report cycles and assessable selected strengths; report recall of verified strengths separately.

**Exclusion:** Unvalidated benchmark, generic self-description, guessed belief.

**Independent validation lead:** none (no exact external theme for construct). Mask skill evidence => unknown not inaccurate; valid alternative strengths accepted.

### CG-24-04 — Weakness awareness

**Canonical FIRE:** Player explicitly identifies recurring weaknesses supported by eligible evidence.

**Canonical MUST NOT FIRE:** A single loss, self-criticism alone or unvalidated detector treated as ground truth.

**Build / operational definition (player; dependencies AS,AG):** Ask player choose recurring weaknesses before feedback; compare with validated negative skill patterns and opportunities, not rating alone; record agreement and uncertainty.

**Active diagnostic or data route:** Ask player to select claimed weaknesses before showing profile; compare only sufficiently supported actual weaknesses.

**Denominator:** Independent reports with assessable weakness categories, plus verified omissions when task requests completeness.

**Exclusion:** One loss, unsupported detector, self-criticism.

**Independent validation lead:** none (no exact external theme for construct). Claimed weakness with sparse evidence must be unknown, not contradicted.

### CG-24-05 — Mistake explanation

**Canonical FIRE:** Player explains the causal chess mechanism of a verified error and why alternative works in a task.

**Canonical MUST NOT FIRE:** Repeating engine evaluation or generic advice, alternative valid explanation rejected, or no explanation elicited.

**Build / operational definition (player; dependencies AS,TACT,Q):** Ask player after showing error but before solution to identify causal mechanism and sound alternative; grade valid cause plus alternative using independent proof/rubric. Selected explanation = recognition, generated explanation separate.

**Active diagnostic or data route:** After committing move but before feedback, identify mechanism of mistake and why better move works; optional generated explanation graded separately from recognition.

**Denominator:** Independent verified-error tasks with elicited explanation and unassisted attempt.

**Exclusion:** Generic engine number, no reason, rejecting valid alternate explanation.

**Independent validation lead:** none (no exact external theme for construct). Same correct move with wrong mechanism must not receive explanation credit.

### CG-24-06 — Opponent-intention understanding

**Canonical FIRE:** Player identifies credible opponent plan/threat supported by position in assessment, distinguishing possibilities from certainty.

**Canonical MUST NOT FIRE:** Assuming actual opponent thoughts, guessing from PGN or unsupported speculative plan.

**Build / operational definition (player; dependencies AS,TH,PLAN):** Ask identify credible opponent threat/objective and whether forced or possible; grade using legal threat/plan witnesses and accepted alternatives. Never claim actual opponent private intent.

**Active diagnostic or data route:** Predict opponent plausible objective and response options from position, allow uncertainty; assess plausible interpretation not access to private intent.

**Denominator:** Independent prompts with determinate credible possibilities or explicitly ambiguous reference.

**Exclusion:** PGN inference, speculative certainty, assuming actual thoughts.

**Independent validation lead:** none (no exact external theme for construct). Two viable opponent plans accepted if task asks possibility; certainty claim unsupported graded separately.

### CG-24-07 — Candidate-move awareness

**Canonical FIRE:** Player lists or identifies relevant viable alternatives in explicit candidate exercise.

**Canonical MUST NOT FIRE:** PGN alone, requiring exhaustive legal list or omitting redundant equivalent move.

**Build / operational definition (player; dependencies AS,Q):** Before hints let player generate relevant candidate moves on board, group by viable mechanism/equivalence class; grade coverage and optionally ranking with rubric. Reuse 15-08 but positive outcome.

**Active diagnostic or data route:** Generate candidate moves directly on board without list, then independently grade relevant distinct classes.

**Denominator:** Independent candidate tasks and required candidate classes.

**Exclusion:** PGN alone, exhaustive legal list, redundant equivalent alternatives.

**Independent validation lead:** none (no exact external theme for construct). Alternate move in same class counted; adding irrelevant move not equivalent to covering missing class.

### CG-24-08 — Calculation self-awareness

**Canonical FIRE:** Player explicitly recognizes uncertainty or limits of calculation and calibrates them to tested results.

**Canonical MUST NOT FIRE:** Long thinking, incorrect move or self-reported uncertainty alone without comparison.

**Build / operational definition (player; dependencies AS,AG):** Before feedback ask certainty about submitted line and where uncertainty begins; compare stated probability/limit with independent line/branch accuracy and actual first failed decision. Report calibration and localization separately.

**Active diagnostic or data route:** Capture confidence/uncertainty before submitting calculation line; compare confidence with independently graded branch errors.

**Denominator:** Independent submitted lines with pre-feedback uncertainty and verified grading.

**Exclusion:** Long thinking, wrong answer alone, uncertainty without comparison.

**Independent validation lead:** none (no exact external theme for construct). Actor correctly predicts branch uncertainty even when first move correct; calibration must use branch outcome, not just move.

### CG-24-09 — Lesson comprehension

**Canonical FIRE:** Correctly explains or applies a lesson's core concept in an independent check.

**Canonical MUST NOT FIRE:** Watching lesson, clicking completion, verbatim copying or assisted response treated as mastery.

**Build / operational definition (player; dependencies AS):** After lesson serve novel unaided item testing core concept (reason and/or application per objective); grade independent response before hints; immediate comprehension distinct from retention.

**Active diagnostic or data route:** Post-lesson novel item asks application and reason before answer reveal; compare pre-lesson baseline and distinguish immediate from retention.

**Denominator:** Independent lesson-linked first assessment attempts with known exposure and valid item.

**Exclusion:** Completion clicks, copying, assistance as mastery.

**Independent validation lead:** none (no exact external theme for construct). Complete video and fail novel item: no comprehension credit from view event.

### CG-24-10 — Concept application

**Canonical FIRE:** Uses learned principle correctly in a novel eligible position where it matters.

**Canonical MUST NOT FIRE:** Exact memorized task, rigid principle despite tactical exception or incidental move.

**Build / operational definition (player; dependencies AS,H,TACT,PLAN):** Find dated learning event then independently eligible novel position with same concept mechanism; grade sound use and rejection of inappropriate use, record transfer in tasks vs real game separately.

**Active diagnostic or data route:** Present uncued new position requiring taught concept; record exposure and independently grade actual application, not lesson completion.

**Denominator:** Independent unseen or functionally distinct eligible opportunities after learning, including valid nonapplication controls.

**Exclusion:** Memorized task, incidental move, rigid principle against tactic.

**Independent validation lead:** none (no exact external theme for construct). Same motif but refutable in new position; correct rejection counts discrimination not miss.

### CG-24-11 — Independent correction

**Canonical FIRE:** After being shown a verified mistake but not solution, independently finds sound correction and preferably explains it.

**Canonical MUST NOT FIRE:** Solution already revealed, hint-assisted correction scored independent, or equivalent valid correction rejected.

**Build / operational definition (player; dependencies AS,Q):** After revealing error but not answer, record first unassisted correction and optional reason; accept any verified sound correction addressing error; separate cue from solution exposure.

**Active diagnostic or data route:** Tell player only original move is wrong, then allow one independent correction before hints; compare with equivalent valid alternatives.

**Denominator:** Independent error-revisit tasks with no prior solution/hint since error, or exposure flagged.

**Exclusion:** Solution shown, hint-assisted, valid alternate rejected.

**Independent validation lead:** none (no exact external theme for construct). Expose solution before attempt; independent flag must be false regardless of correctness.

### CG-24-12 — Post-game reflection quality

**Canonical FIRE:** Identifies relevant causal turning points, alternatives and actionable lesson consistent with actual game evidence.

**Canonical MUST NOT FIRE:** Length of reflection, self-blame, repeating result or irrelevant engine numbers.

**Build / operational definition (player; dependencies AS,H,Q):** Ask player identify turning point(s), mechanism, better alternative and actionable lesson before report; grade against independently reviewed causal transitions, multiple valid turning points accepted; component scores separate.

**Active diagnostic or data route:** Before analysis, ask player to identify actual turning points and select an actionable lesson; optional independent explanation with reviewed rubric.

**Denominator:** Independent post-game reflections with verified complete evidence and elicited components.

**Exclusion:** Length, self-blame, engine numbers, unrelated lesson.

**Independent validation lead:** none (no exact external theme for construct). Long generic reflection scores below short accurate cause/alternative; alternate valid turning point accepted.

### CG-24-13 — Perceived-versus-actual weakness

**Canonical FIRE:** Explicit stated weakness meaningfully diverges from a reliable opportunity-adjusted skill profile or impact analysis.

**Canonical MUST NOT FIRE:** No self-report, insufficient skill evidence, subjective goals dismissed or arbitrary score differences.

**Build / operational definition (player; dependencies AS,AG):** Compare explicit stated priority weakness with validated opportunity-adjusted profile and estimated impact under player's own goals; identify significant mismatch only with credible evidence and comparable categories, label disagreement not diagnosis.

**Active diagnostic or data route:** Collect player-selected perceived weaknesses before profile; compare with validated evidence and distinguish unknown from mismatch.

**Denominator:** Independent self-report/profile pairs with sufficient evidence and declared goal; uncertainty propagated.

**Exclusion:** Missing report, sparse profile, arbitrary score gap, subjective goal conflict.

**Independent validation lead:** none (no exact external theme for construct). User chooses endgame practice as personal goal while tactical bottleneck exists; do not label goal wrong without claim of actual weakest skill.

## Part II — 126 former outside-brief rows

## Prerequisite (67)

### CG-01-02 — Underconfidence

**Canonical FIRE (prior catalogue copy):** Repeatedly forgoes sound active options in favor of inferior defensive choices when facing stronger opposition, beyond the player's normal pattern.

**Canonical MUST NOT FIRE (prior catalogue copy):** Sound caution, objectively dangerous positions, unfamiliar openings, or a stronger opponent simply creating harder decisions.

**Source blocker:** move_activity_class: nothing stored says whether a move is active or passive. Measured 2026-11-30, the blunder-rate shorthand for this is false on our corpus.

**Evidence route:** HYBRID

**Build and diagnostic/data acquisition:** Build activity vector and quality oracle; present active and defensive alternatives in mixed positions, then collect confidence before feedback. Compare real-game choices versus stronger and similar opponents.

**Eligibility, denominator or falsifier:** Only positions with sound active and inferior defensive alternatives; necessary defense and equally sound quiet play must not count. Assessment supports choice pattern, not inferred intimidation.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-01-04 — Opponent underestimation

**Canonical FIRE (prior catalogue copy):** Against lower-rated opponents, repeatedly makes avoidable threat-checking errors with corroborating rushed or shallow decisions.

**Canonical MUST NOT FIRE (prior catalogue copy):** A quick correct move, a forced response, or a single missed threat. Cannot establish what the player believed.

**Source blocker:** threat_was_ignorable: needs CG-05-02's prover -- a concrete opponent threat existed and the move failed to address it.

**Evidence route:** HYBRID

**Build and diagnostic/data acquisition:** Use CG-05-02 threat proof; unlabelled threat-check exercises with matched opponent-rating contexts, capture move and clock.

**Eligibility, denominator or falsifier:** Compare preventable threat opportunities across rating groups; harmless threats and sound counterplay are controls.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-01-06 — Excessive respect

**Canonical FIRE (prior catalogue copy):** Against stronger opponents, repeatedly chooses needless concessions or passive moves despite safe active alternatives.

**Canonical MUST NOT FIRE (prior catalogue copy):** Necessary retreat, prophylaxis, sound simplification or a genuinely dangerous threat.

**Source blocker:** move_activity_class (same as CG-01-02).

**Evidence route:** HYBRID

**Build and diagnostic/data acquisition:** Use activity and consequence providers; give defensive-looking positions with safe space-gaining or active replies.

**Eligibility, denominator or falsifier:** Eligible avoidable concessions with sound active alternative; forced concessions and sound prophylaxis excluded.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-01-07 — Unnecessary aggression

**Canonical FIRE (prior catalogue copy):** Against favored opposition, repeatedly initiates unsound attacks when sound non-attacking alternatives are available.

**Canonical MUST NOT FIRE (prior catalogue copy):** Sound aggression, practical counterplay in a lost position, or a prepared opening sacrifice.

**Source blocker:** unsound_attack_class: needs an attack-initiation classifier.

**Evidence route:** HYBRID

**Build and diagnostic/data acquisition:** Classify attack initiation and prove refutation; mix attack-ready and preparation-needed positions without announcing which.

**Eligibility, denominator or falsifier:** Denominator discretionary attack opportunities by opponent group; sound attacks and necessary tactical complications negative.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-01-10 — Material-advantage carelessness

**Canonical FIRE (prior catalogue copy):** After meaningful material gain, repeatedly neglects immediate actionable threats or piece safety despite a safe continuation.

**Canonical MUST NOT FIRE (prior catalogue copy):** Material gain with inadequate compensation assessment, forced losses, or an opponent's strong tactical resource that is difficult to foresee.

**Source blocker:** material_balance: cheap to derive from fen_before, but no stored field carries it and the loader does not read FENs.

**Evidence route:** HYBRID

**Build and diagnostic/data acquisition:** Derive material balance from FEN; test matched piece-safety decisions at material advantages and balanced positions.

**Eligibility, denominator or falsifier:** Match difficulty/clock and material changes; no excess errors under lead means no fault.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-01-12 — Decision hesitation

**Canonical FIRE (prior catalogue copy):** Repeatedly consumes disproportionate time in genuinely routine, low-risk positions, with sufficient clock and a clear playable move.

**Canonical MUST NOT FIRE (prior catalogue copy):** Complex positions, deliberate verification at critical moments, disconnects or clock pauses.

**Source blocker:** is_critical is OUTCOME-DERIVED, so it cannot slice the position before the move. analysis_interpreter.py:440 sets it when cp_loss >= 100; verified in stored data 2026-11-30 -- 100% of >=100cp errors are marked critical and 90.6% of critical moves are >=100cp errors. Needs a pre-move criticality measure, not derived from the error (Mohit ruling 5).

**Evidence route:** HYBRID

**Build and diagnostic/data acquisition:** Replace circular criticality; record response times for independently calibrated routine and critical decisions with adequate time.

**Eligibility, denominator or falsifier:** Compare matched elapsed-time distributions, exclude forced/theory and interruptions; slow hard choices not hesitation.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-02-02 — Critical-position rushing

**Canonical FIRE (prior catalogue copy):** At a genuinely consequential branching decision, spends unusually little available time and overlooks a material consequence.

**Canonical MUST NOT FIRE (prior catalogue copy):** Forced best move, known theory, instant correct tactic, or severe clock constraint.

**Source blocker:** is_critical is OUTCOME-DERIVED, so it cannot slice the position before the move. analysis_interpreter.py:440 sets it when cp_loss >= 100; verified in stored data 2026-11-30 -- 100% of >=100cp errors are marked critical and 90.6% of critical moves are >=100cp errors. Needs a pre-move criticality measure, not derived from the error (Mohit ruling 5).

**Evidence route:** HYBRID

**Build and diagnostic/data acquisition:** Independent criticality and difficulty plus actual clock; present critical and ordinary decisions with sufficient time and free choice of pace.

**Eligibility, denominator or falsifier:** Count rushed avoidable errors among discretionary critical decisions; forced time pressure and obvious moves are controls.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-02-05 — Automatic recapture

**Canonical FIRE (prior catalogue copy):** Immediately recaptures in an exchange when a concrete superior alternative, such as an intermediate move, is available.

**Canonical MUST NOT FIRE (prior catalogue copy):** Forced or sound recapture; a negligible preference between equivalent recaptures.

**Source blocker:** is_recapture: needs the previous ply's capture square; the loader does not carry opponent moves.

**Evidence route:** HYBRID

**Build and diagnostic/data acquisition:** Replay previous capture including en passant; enumerate recapture and sound intermediate moves. Give unlabelled recapture traps and normal recaptures.

**Eligibility, denominator or falsifier:** Eligible positions with viable better intermediate action; forced or equally sound recaptures not failure.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-02-06 — Premature attack

**Canonical FIRE (prior catalogue copy):** Launches an attack before a necessary preparatory condition is met, and that omission makes the attack unsound or materially less effective.

**Canonical MUST NOT FIRE (prior catalogue copy):** Sound early attack, justified urgency, or incomplete development that is irrelevant to the attack.

**Source blocker:** attack_initiation_class (same as CG-01-07).

**Evidence route:** HYBRID

**Build and diagnostic/data acquisition:** Use attack initiation and preparation objective graph; test attack-now versus improve/support positions against verified defense.

**Eligibility, denominator or falsifier:** Only avoidable failure attributable to missing preparation; justified immediate attack negative.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-02-08 — Premature pawn break

**Canonical FIRE (prior catalogue copy):** Initiates a structural break before necessary support or coordination, exposing a concrete weakness that preparation could avoid.

**Canonical MUST NOT FIRE (prior catalogue copy):** Forced break, sound tactical break, or merely opening a file while behind in development.

**Source blocker:** pawn_break_class: no stored field marks a break.

**Evidence route:** HYBRID

**Build and diagnostic/data acquisition:** Use pawn_tension, pawn structure and candidate proof; test break now versus prepare or hold.

**Eligibility, denominator or falsifier:** Count consequential break opportunities; timing must explain loss, not arbitrary pawn movement.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-02-09 — Impatient simplification

**Canonical FIRE (prior catalogue copy):** Unnecessarily resolves tension or trades into a meaningfully inferior position when maintaining tension is safe and useful.

**Canonical MUST NOT FIRE (prior catalogue copy):** Sound winning conversion, defensive trade, equal alternatives or a subjective preference for simpler play.

**Source blocker:** tension_release_class.

**Evidence route:** HYBRID

**Build and diagnostic/data acquisition:** Classify existing tension and its release; test retain/trade choices with matched evaluation.

**Eligibility, denominator or falsifier:** Eligible tension with a better holding move; forced exchanges and sound simplification negative.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-02-10 — Quiet-position impatience

**Canonical FIRE (prior catalogue copy):** In a position with no urgent forcing need, repeatedly creates avoidable unsound complications instead of useful calm play.

**Canonical MUST NOT FIRE (prior catalogue copy):** Sound dynamic play, needed counterplay, legitimate pawn break or merely choosing a tactical line.

**Source blocker:** unsound_complication_class.

**Evidence route:** HYBRID

**Build and diagnostic/data acquisition:** Calibrate quiet positions, complexity and soundness; give quiet improving choices versus refutable complications.

**Eligibility, denominator or falsifier:** Eligible nonurgent positions with safe alternatives; sound sharp choices and necessary counterplay excluded.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-02-13 — Plan abandonment

**Canonical FIRE (prior catalogue copy):** A coherent, still viable plan is dropped without a relevant position change and the replacement causes a meaningful concession.

**Canonical MUST NOT FIRE (prior catalogue copy):** Necessary tactical response, justified reprioritization, or an unknown plan inferred from one move.

**Source blocker:** plan_continuity_class.

**Evidence route:** HYBRID

**Build and diagnostic/data acquisition:** Use objective graph and sequence history; play from reviewed plans, introduce either valid or invalidating replies.

**Eligibility, denominator or falsifier:** Among viable plan-continuation opportunities; adapting to new threats or finishing objective is not abandonment.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-02-14 — Repetitive maneuvering

**Canonical FIRE (prior catalogue copy):** Repeated piece moves fail to improve the position or achieve a justified waiting objective while a useful alternative exists.

**Canonical MUST NOT FIRE (prior catalogue copy):** Repetition to draw, triangulation, prophylactic maneuver, avoiding zugzwang or forced repositioning.

**Source blocker:** maneuver_repetition: derivable from the move list, but the loader keeps no per-piece move history.

**Evidence route:** HYBRID

**Build and diagnostic/data acquisition:** Track piece identity through legal history; measure repeated nonprogress moves against viable improvements. Use playable quiet positions.

**Eligibility, denominator or falsifier:** Count independent maneuvering episodes with available improvement; useful waiting, repetition for draw and forced defense negative.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-03-01 — Time-pressure collapse

**Canonical FIRE (prior catalogue copy):** Decision quality falls materially in low-clock situations relative to comparable decisions with adequate time, beyond normal time-control effects.

**Canonical MUST NOT FIRE (prior catalogue copy):** A single flag, forced loss, harder late-game positions, or no reliable clock records.

**Source blocker:** clock remaining. human_model.clocks_s exists on 282 of 600 sampled games (47%); the loader does not read it yet.

**Evidence route:** HYBRID

**Build and diagnostic/data acquisition:** Load clocks and increment; randomize matched position sets across generous and constrained time in private exercises; compare real clocks separately.

**Eligibility, denominator or falsifier:** Quality conditional on pre-move difficulty and time control; untimed mistakes or harder positions alone do not qualify.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-03-03 — Complexity overload

**Canonical FIRE (prior catalogue copy):** A disproportionate rise in avoidable errors in positions with multiple consequential lines or competing threats.

**Canonical MUST NOT FIRE (prior catalogue copy):** Long engine lines alone, forced tactical positions, or errors caused mainly by low clock.

**Source blocker:** pre_move_difficulty, and Mohit's ruling of 2026-11-30 forbids defining it from the resulting error.

**Evidence route:** HYBRID

**Build and diagnostic/data acquisition:** Build independently calibrated difficulty and complexity; use matched multi-branch and simple tasks at fixed clock budget.

**Eligibility, denominator or falsifier:** Estimate excess errors by branch complexity after skill/time controls; a single hard tactic or long PV is not overload.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-03-06 — Material-loss response

**Canonical FIRE (prior catalogue copy):** A change in decision quality, pace or risk after actual material loss, across comparable independent subsequent decisions.

**Canonical MUST NOT FIRE (prior catalogue copy):** Sound sacrifice with compensation, forced follow-up losses, or a single immediately forced reply.

**Source blocker:** material_balance (same as CG-01-10).

**Evidence route:** HYBRID

**Build and diagnostic/data acquisition:** Track material changes from coherent games; compare decisions before and after verified loss. In exercises start from matched setback and no-setback scenarios.

**Eligibility, denominator or falsifier:** Measure quality and pace within matched windows; distinguish actual losses from simulated setback response and harder resulting boards.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-03-07 — King-attack response

**Canonical FIRE (prior catalogue copy):** When facing a real actionable king threat, chooses or misses a response that addresses it while preserving best feasible chances.

**Canonical MUST NOT FIRE (prior catalogue copy):** Harmless checks, decorative attacking geometry, or a forced mate with no prevention available at that moment.

**Source blocker:** king_threat_prover.

**Evidence route:** HYBRID

**Build and diagnostic/data acquisition:** Use concrete king threat proof and response grading; mix genuine and harmless king attacks, allow counterplay.

**Eligibility, denominator or falsifier:** Count preventable verified threats; sound king defense or counterattack qualifies, unavoidable losses excluded.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-03-09 — Must-win performance

**Canonical FIRE (prior catalogue copy):** Decision quality and outcomes in situations independently established as requiring a win by event rules or player-stated goal.

**Canonical MUST NOT FIRE (prior catalogue copy):** Assuming every rated game or final round is must-win; no known standings or goal.

**Source blocker:** event standings and stated goals are not captured.

**Evidence route:** HYBRID

**Build and diagnostic/data acquisition:** Capture real standings/event rules or stated goals; private scenario task with explicitly declared must-win objective and matched normal objective.

**Eligibility, denominator or falsifier:** Only verified real must-win games support actual tournament claim; exercise measures scenario behavior, not historical event performance.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-03-10 — Critical-moment performance

**Canonical FIRE (prior catalogue copy):** Correctness of meaningful decisions where plausible choices lead to substantially different chess outcomes.

**Canonical MUST NOT FIRE (prior catalogue copy):** High evaluation alone, forced moves with no meaningful alternative, or large engine swings unrelated to the decision.

**Source blocker:** is_critical is OUTCOME-DERIVED, so it cannot slice the position before the move. analysis_interpreter.py:440 sets it when cp_loss >= 100; verified in stored data 2026-11-30 -- 100% of >=100cp errors are marked critical and 90.6% of critical moves are >=100cp errors. Needs a pre-move criticality measure, not derived from the error (Mohit ruling 5).

**Evidence route:** HYBRID

**Build and diagnostic/data acquisition:** Independent consequence criticality; mixed high/low impact decisions with matched difficulty, record move quality.

**Eligibility, denominator or falsifier:** Report quality among eligible high-impact opportunities, not a cp-loss-defined cohort; forced choices excluded.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-03-13 — Counterplay resilience

**Canonical FIRE (prior catalogue copy):** Finds credible active threats or resources in inferior positions where passive play would offer worse chances.

**Canonical MUST NOT FIRE (prior catalogue copy):** Unsound desperation in a defensible position, irrelevant checks, or merely moving an attacking piece.

**Source blocker:** move_activity_class (same as CG-01-02).

**Evidence route:** HYBRID

**Build and diagnostic/data acquisition:** Activity provider and counterplay proof; playable worse positions with genuine active defenses and passive alternatives.

**Eligibility, denominator or falsifier:** Count viable counterplay opportunities, not all losing positions; forced defense and unsound attack excluded.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-03-15 — Excessive risk after setback

**Canonical FIRE (prior catalogue copy):** After a setback, repeatedly selects avoidably worse volatile continuations despite sound stabilizing choices.

**Canonical MUST NOT FIRE (prior catalogue copy):** Necessary counterplay when losing, sound complications, or risk present before the setback.

**Source blocker:** risk_class.

**Evidence route:** HYBRID

**Build and diagnostic/data acquisition:** Risk model plus pre/post setback sequences; give matched sound and refutable sharp choices after a controlled setback or neutral event.

**Eligibility, denominator or falsifier:** Compare risk conditional on context; sound necessary complications or actual loss without choice not fault.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-04-09 — Opening repetition after loss

**Canonical FIRE (prior catalogue copy):** After losses linked to a specific opening mistake, repeats that same avoidable error or inferior choice without adaptation.

**Canonical MUST NOT FIRE (prior catalogue copy):** Replaying a sound opening, different opponent deviations, or a loss unrelated to the opening.

**Source blocker:** needs per-opening history ordered in time.

**Evidence route:** LONGITUDINAL

**Build and diagnostic/data acquisition:** Replay dated opening history with transposition keys; serve delayed unlabelled variants of previously lost opening positions.

**Eligibility, denominator or falsifier:** Repeated same mechanism after exposure; different opening errors and sound deviations do not count. Exercise recall is separate from game recurrence.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-04-10 — Rating-loss recovery pattern

**Canonical FIRE (prior catalogue copy):** Following a measurable rating drop, a repeated change in pace, risk, game frequency or quality occurs relative to baseline.

**Canonical MUST NOT FIRE (prior catalogue copy):** Normal rating fluctuations or attributing motivation to regain rating without player confirmation.

**Source blocker:** needs the rating series over dated games.

**Evidence route:** LONGITUDINAL

**Build and diagnostic/data acquisition:** Import reliable dated rating history within pool; track next-game pace, risk and frequency around rating declines.

**Eligibility, denominator or falsifier:** Match normal periods and exposure; cannot synthesize actual rating history from drills.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-04-11 — Time-control switching

**Canonical FIRE (prior catalogue copy):** Observable transition to a different time control after setbacks, recurring more than ordinary switching.

**Canonical MUST NOT FIRE (prior catalogue copy):** Planned schedule, platform queue changes or inference of emotional motivation from switching alone.

**Source blocker:** needs the ordered game sequence.

**Evidence route:** LONGITUDINAL

**Build and diagnostic/data acquisition:** Track ordered game starts and time controls; compare switching probability after losses versus comparable non-losses.

**Eligibility, denominator or falsifier:** Eligible next-game transitions only; planned switching and missing sessions cannot support claim.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-04-12 — Performance volatility

**Canonical FIRE (prior catalogue copy):** Repeated large swings in comparable game or decision quality exceeding expected sampling variation.

**Canonical MUST NOT FIRE (prior catalogue copy):** Rating fluctuations alone, alternating easy/hard opposition or very small samples.

**Source blocker:** needs per-game quality as a series.

**Evidence route:** LONGITUDINAL

**Build and diagnostic/data acquisition:** Compute game-level difficulty-adjusted quality with observation uncertainty; estimate between-game variation. Repeated mixed mini-tests separately measure task consistency.

**Eligibility, denominator or falsifier:** Do not confuse sampling variance, game length or varying difficulty with volatility.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-04-14 — Session sweet spot

**Canonical FIRE (prior catalogue copy):** A supported range of session length associated with best comparable performance for this player.

**Canonical MUST NOT FIRE (prior catalogue copy):** A universal optimum, tiny samples, or treating correlation as a prescription with guaranteed effect.

**Source blocker:** same session boundaries.

**Evidence route:** LONGITUDINAL

**Build and diagnostic/data acquisition:** Define session boundaries with sensitivity checks; fit quality versus session length using game clusters. Offer optional planned break experiment.

**Eligibility, denominator or falsifier:** Enough sessions across lengths; self-selected breaks and later harder games do not prove optimum or causal benefit.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-18-02 — Critical-move time allocation

**Canonical FIRE (prior catalogue copy):** At meaningful critical decisions with usable clock, allocates time commensurate with difficulty or needlessly under/overallocates.

**Canonical MUST NOT FIRE (prior catalogue copy):** Forced or memorized moves, low clock constraint or longer time automatically scored as better.

**Source blocker:** is_critical is OUTCOME-DERIVED, so it cannot slice the position before the move. analysis_interpreter.py:440 sets it when cp_loss >= 100; verified in stored data 2026-11-30 -- 100% of >=100cp errors are marked critical and 90.6% of critical moves are >=100cp errors. Needs a pre-move criticality measure, not derived from the error (Mohit ruling 5).

**Evidence route:** HYBRID

**Build and diagnostic/data acquisition:** Use independent criticality; record discretionary thinking time in mixed tasks and games.

**Eligibility, denominator or falsifier:** Compare time allocation to high-impact vs routine decisions matched for difficulty/clock; no claim from raw time alone.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-18-03 — Easy-move time waste

**Canonical FIRE (prior catalogue copy):** Spends disproportionate time on a genuinely straightforward decision with meaningful downstream clock cost.

**Canonical MUST NOT FIRE (prior catalogue copy):** Deliberate safety check, hidden complication, interruption or plenty of surplus time with no consequence.

**Source blocker:** is_critical is OUTCOME-DERIVED, so it cannot slice the position before the move. analysis_interpreter.py:440 sets it when cp_loss >= 100; verified in stored data 2026-11-30 -- 100% of >=100cp errors are marked critical and 90.6% of critical moves are >=100cp errors. Needs a pre-move criticality measure, not derived from the error (Mohit ruling 5).

**Evidence route:** HYBRID

**Build and diagnostic/data acquisition:** Use calibrated ease, familiarity and clock cost; timed mixed position bank including simple but high-impact decisions.

**Eligibility, denominator or falsifier:** Count excessive time on manageable choices with opportunity cost; thoughtful sound planning excluded.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-18-04 — Difficult-move rushing

**Canonical FIRE (prior catalogue copy):** Makes a damaging overly quick choice at a challenging independent decision while enough time remains.

**Canonical MUST NOT FIRE (prior catalogue copy):** Accurate quick recognition, forced move or low-clock necessity.

**Source blocker:** is_critical is OUTCOME-DERIVED, so it cannot slice the position before the move. analysis_interpreter.py:440 sets it when cp_loss >= 100; verified in stored data 2026-11-30 -- 100% of >=100cp errors are marked critical and 90.6% of critical moves are >=100cp errors. Needs a pre-move criticality measure, not derived from the error (Mohit ruling 5).

**Evidence route:** HYBRID

**Build and diagnostic/data acquisition:** Use human difficulty independent of actual move; compare self-paced errors on difficult choices vs comparable ordinary pace.

**Eligibility, denominator or falsifier:** Require available time and voluntary rushing, exclude imposed time shortage.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-18-07 — Endgame time reserve

**Canonical FIRE (prior catalogue copy):** Records usable remaining clock at meaningful endgame entry under actual increment/time-control context.

**Canonical MUST NOT FIRE (prior catalogue copy):** Games without ending, missing clocks or a universal minimum independent of difficulty.

**Source blocker:** clock remaining (same as CG-03-01).

**Evidence route:** GAME

**Build and diagnostic/data acquisition:** Load clock ledger and versioned phase boundary; read actual clock before first endgame decision. Private full-game training can collect future samples.

**Eligibility, denominator or falsifier:** Endgames with known clock and time control only; no inferred reserve from move times alone.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-18-08 — Self-created time trouble

**Canonical FIRE (prior catalogue copy):** Reaches avoidably low clock after prior repeated inefficient allocation while less costly choices existed.

**Canonical MUST NOT FIRE (prior catalogue copy):** Time trouble caused by necessary deep defense, initial short time control, lag or absent earlier clock data.

**Source blocker:** clock remaining (same as CG-03-01).

**Evidence route:** HYBRID

**Build and diagnostic/data acquisition:** Replay legal clock transitions incl increment/delay; use clock-budget mini-games with optional time allocation.

**Eligibility, denominator or falsifier:** Attribute avoidable earlier spending only with sufficient original clock and matched difficulty; initial short controls not self-created trouble.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-18-09 — Time-trouble effectiveness

**Canonical FIRE (prior catalogue copy):** Observes decision quality when clock is genuinely constrained, compared with comparable positions.

**Canonical MUST NOT FIRE (prior catalogue copy):** Flagging alone, all late moves assumed low time or comparing different time controls unadjusted.

**Source blocker:** clock remaining (same as CG-03-01).

**Evidence route:** HYBRID

**Build and diagnostic/data acquisition:** Load real clock and model low-time quality; test matched positions under different budgets privately.

**Eligibility, denominator or falsifier:** Report actual low-clock decision quality vs reference; exercise evidence separate, no personality label.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-18-10 — Increment utilization

**Canonical FIRE (prior catalogue copy):** In increment games, uses available added time to preserve usable clock and decision quality when choices exist.

**Canonical MUST NOT FIRE (prior catalogue copy):** No increment, forced moves or assuming every move must consume less than increment.

**Source blocker:** increment is not parsed; time_control stores a category string such as 'blitz', not the base+increment.

**Evidence route:** GAME+EXERCISE

**Build and diagnostic/data acquisition:** Parse base, increment, delay and clock semantics; run private incremental clock mini-games and measure budget usage.

**Eligibility, denominator or falsifier:** Only known increment games, correct clock accounting; spending increment productively not waste.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-18-15 — Time-advantage exploitation

**Canonical FIRE (prior catalogue copy):** With meaningful clock advantage, uses it to choose sound moves or maintain practical pressure without needless board risk.

**Canonical MUST NOT FIRE (prior catalogue copy):** Opponent flags alone, unsafe complication or clock advantage too small to matter.

**Source blocker:** the opponent's clock is not stored.

**Evidence route:** GAME+EXERCISE

**Build and diagnostic/data acquisition:** Capture both clocks; play matched favorable clock-lead situations against bots with stable strength.

**Eligibility, denominator or falsifier:** Eligible real clock leads plus sound board alternatives; no attribution to time lead without actual opponent clock.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-18-16 — Time-disadvantage resilience

**Canonical FIRE (prior catalogue copy):** Maintains sound decision quality under meaningful relative clock deficit when viable choices exist.

**Canonical MUST NOT FIRE (prior catalogue copy):** Both players in same constraint, opponent gifts or forced moves.

**Source blocker:** the opponent's clock is not stored.

**Evidence route:** GAME+EXERCISE

**Build and diagnostic/data acquisition:** Capture both clocks; test clock-deficit scenarios without increasing board difficulty.

**Eligibility, denominator or falsifier:** Quality conditional on actual deficit and position; forced losses and artificial timer failures do not establish real-game resilience.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-18-17 — Clock-awareness pattern

**Canonical FIRE (prior catalogue copy):** Repeatedly adjusts decision pace appropriately to changing usable clock and position difficulty.

**Canonical MUST NOT FIRE (prior catalogue copy):** Clock decline alone, no time data or claiming actual awareness without evidence.

**Source blocker:** clock remaining (same as CG-03-01).

**Evidence route:** HYBRID

**Build and diagnostic/data acquisition:** Load remaining clock and increment, compare pace adaptation across budget states; use clock-budget drills.

**Eligibility, denominator or falsifier:** Require adequate choice and expected response-time baseline; speed changes alone not clock awareness.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-18-18 — Optimal personal thinking time

**Canonical FIRE (prior catalogue copy):** A supported range of move times associated with best comparable decisions subject to real clock budget.

**Canonical MUST NOT FIRE (prior catalogue copy):** A single universal seconds target, causal guarantee, forced moves or data outside supported context.

**Source blocker:** needs a multi-bucket curve, not a two-group comparison.

**Evidence route:** HYBRID

**Build and diagnostic/data acquisition:** Fit held-out personal time-quality curve by difficulty and clock; optional randomized budget blocks estimate response to allocated time.

**Eligibility, denominator or falsifier:** Report range with uncertainty, avoid causal optimum from observational bins and avoid extrapolation outside support.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-19-02 — Material-advantage conversion

**Canonical FIRE (prior catalogue copy):** Converts a meaningful actual material advantage with sufficient positional prospects through sound play.

**Canonical MUST NOT FIRE (prior catalogue copy):** Nominal material up but objectively worse, forced loss or win solely by flag.

**Source blocker:** needs episodes plus material_balance.

**Evidence route:** HYBRID

**Build and diagnostic/data acquisition:** Derive material advantage and exact/engine winning prospects; replay coherent episodes; practice conversion from matched advantages.

**Eligibility, denominator or falsifier:** One episode per independent material lead; theoretical draws, timeout and opponent gifts separated.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-19-03 — Positional-advantage conversion

**Canonical FIRE (prior catalogue copy):** Turns a stable strategic edge into sustained winning prospects or tangible gain through sound independent decisions.

**Canonical MUST NOT FIRE (prior catalogue copy):** Material-only tactic, weak evaluation edge or opponent gift without player contribution.

**Source blocker:** needs an EDGE band in the episode extractor. The object exists and runs as of 2026-12-01 (CG-19-01 and nine others read it), but its bands are winning >= 300, balanced < 100 and losing <= -300, so 100..300 and -300..-100 are UNSETTLED and never become established states. Adding a band changes what every episode row sees and needs its own measurement.

**Evidence route:** HYBRID

**Build and diagnostic/data acquisition:** Add separately calibrated stable positional edge states with hysteresis; use playable positional conversion tasks.

**Eligibility, denominator or falsifier:** Eligible stable edges only; no material-only shortcut or claim that small engine oscillation is leakage.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-19-04 — Initiative conversion

**Canonical FIRE (prior catalogue copy):** Uses temporary credible pressure to obtain durable advantage, material or mate before it dissipates.

**Canonical MUST NOT FIRE (prior catalogue copy):** Harmless checks, existing advantage unrelated to initiative or opponent mistake alone.

**Source blocker:** needs episodes plus an initiative measure.

**Evidence route:** HYBRID

**Build and diagnostic/data acquisition:** Prove initiative and concrete concessions; track from transient pressure to durable gain in game episodes and reviewed exercises.

**Eligibility, denominator or falsifier:** Initiative must be genuine, and conversion attributable; unrelated later opponent blunder negative.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-19-05 — Opening advantage conversion

**Canonical FIRE (prior catalogue copy):** A meaningful advantage established at opening transition is later converted; record whether preserved or reacquired after loss.

**Canonical MUST NOT FIRE (prior catalogue copy):** Advantage first gained later, minor first-move edge or attributing entire win to opening.

**Source blocker:** needs an EDGE band in the episode extractor. The object exists and runs as of 2026-12-01 (CG-19-01 and nine others read it), but its bands are winning >= 300, balanced < 100 and losing <= -300, so 100..300 and -300..-100 are UNSETTLED and never become established states. Adding a band changes what every episode row sees and needs its own measurement. Also needs a phase boundary for "leaving the opening"; the episode object carries move numbers, so that half is available.

**Evidence route:** HYBRID

**Build and diagnostic/data acquisition:** Define opening exit and stable edge independently; play from opening advantages and track preservation.

**Eligibility, denominator or falsifier:** Count eligible exit episodes; do not blame opening for a much later unrelated loss.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-19-12 — Opponent-mistake exploitation

**Canonical FIRE (prior catalogue copy):** Opponent makes meaningful avoidable error and player chooses a sound response realizing its available benefit.

**Canonical MUST NOT FIRE (prior catalogue copy):** Harmless move, advantage already available unchanged, or equivalent alternative labeled miss.

**Source blocker:** needs the opponent's rows, which the loader filters out.

**Evidence route:** HYBRID

**Build and diagnostic/data acquisition:** Reconstruct opponent pre/post move and evaluate actual reply if engine available; use fresh post-error positions to test exploitation.

**Eligibility, denominator or falsifier:** Only verified opponent mistakes creating meaningful opportunities; no opponent error inferred from player row alone.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-19-15 — Practical survival

**Canonical FIRE (prior catalogue copy):** In inferior but playable position, creates/preserves credible chances against human opposition without unnecessary concession.

**Canonical MUST NOT FIRE (prior catalogue copy):** Unsound move in defensible position, flag-only survival or attributing opponent error solely to skill.

**Source blocker:** needs an EDGE band in the episode extractor. The object exists and runs as of 2026-12-01 (CG-19-01 and nine others read it), but its bands are winning >= 300, balanced < 100 and losing <= -300, so 100..300 and -300..-100 are UNSETTLED and never become established states. Adding a band changes what every episode row sees and needs its own measurement.

**Evidence route:** HYBRID

**Build and diagnostic/data acquisition:** Calibrate playable disadvantage and practical chances; play out defensible worse positions versus fixed bots; measure real survival episodes separately.

**Eligibility, denominator or falsifier:** Exclude forced lost positions without resources; opponent gifts do not establish defensive skill.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-21-09 — Open positions

**Canonical FIRE (prior catalogue copy):** Includes positions with strategically meaningful open central lines and freedom of piece play.

**Canonical MUST NOT FIRE (prior catalogue copy):** Any open flank file, temporary tactical opening or classification based only on opening name.

**Source blocker:** pawn_structure_class: open / closed / semi-open.

**Evidence route:** GAME+EXERCISE

**Build and diagnostic/data acquisition:** Use centre_state and reviewed open-centre labels; sample mixed open-centre positions without concept cue.

**Eligibility, denominator or falsifier:** Report performance on eligible open-centre decisions; open file alone insufficient.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-21-10 — Closed positions

**Canonical FIRE (prior catalogue copy):** Includes positions with materially locked pawn structure restricting central lines and requiring related plans.

**Canonical MUST NOT FIRE (prior catalogue copy):** Quiet positions without locked structure, or same opening family automatically closed.

**Source blocker:** pawn_structure_class.

**Evidence route:** GAME+EXERCISE

**Build and diagnostic/data acquisition:** Use centre_state with locked central pawn relationships; offer closed-centre maneuver and break positions.

**Eligibility, denominator or falsifier:** Exclude temporarily blocked single file or ambiguous centres; no diagnosis from slice alone.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-21-11 — Semi-open positions

**Canonical FIRE (prior catalogue copy):** Includes intermediate structures with meaningful partially open lines alongside retained central barriers, under declared convention.

**Canonical MUST NOT FIRE (prior catalogue copy):** Ambiguous positions forced into category or ECO name as proxy for actual structure.

**Source blocker:** pawn_structure_class.

**Evidence route:** GAME+EXERCISE

**Build and diagnostic/data acquisition:** Define semi-open centre as reviewed mixed state distinct from semi-open file; sample matching positions.

**Eligibility, denominator or falsifier:** Preserve unknown/mixed where no validated class; no forced partition of every board.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-21-14 — Complex positions

**Canonical FIRE (prior catalogue copy):** Includes decisions with multiple consequential branches, competing threats or hard evaluation under a declared difficulty criterion.

**Canonical MUST NOT FIRE (prior catalogue copy):** Many legal moves or long engine PV alone, forced line or retrospective loss alone.

**Source blocker:** pre_move_difficulty, not derived from the error (ruling 5).

**Evidence route:** GAME+EXERCISE

**Build and diagnostic/data acquisition:** Use independent complexity measure and calibrated difficulty separately; select multi-branch tasks.

**Eligibility, denominator or falsifier:** Slice on pre-move complexity, not actual error; report difficulty and quality independently.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-21-15 — Simple positions

**Canonical FIRE (prior catalogue copy):** Includes genuinely manageable decisions with clear consequences and few materially distinct relevant alternatives.

**Canonical MUST NOT FIRE (prior catalogue copy):** Only one legal move scored as independent skill, hidden tactical complexity or arbitrary low move count.

**Source blocker:** pre_move_difficulty (same as CG-21-14).

**Evidence route:** GAME+EXERCISE

**Build and diagnostic/data acquisition:** Use independently classified manageable/simple positions; mixed task sample matched to time control.

**Eligibility, denominator or falsifier:** Do not infer simplicity from playing correctly or low material alone.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-21-16 — Symmetrical positions

**Canonical FIRE (prior catalogue copy):** Includes materially relevant mirrored pawn/material structure where symmetrical plans matter.

**Canonical MUST NOT FIRE (prior catalogue copy):** Only initial board, superficial symmetry ignoring piece placement or forced symmetric move.

**Source blocker:** structure_symmetry_class.

**Evidence route:** GAME+EXERCISE

**Build and diagnostic/data acquisition:** Compare pawn structures under colour/rank reflection, record exact and calibrated approximate symmetry separately.

**Eligibility, denominator or falsifier:** Exclude equal pawn counts with asymmetric locations; descriptive slice, not weakness.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-21-17 — Asymmetrical positions

**Canonical FIRE (prior catalogue copy):** Includes meaningful structural/material imbalance requiring different plans for both sides.

**Canonical MUST NOT FIRE (prior catalogue copy):** Minor coordinate asymmetry with no strategic consequence or all positions after opening labeled asymmetrical.

**Source blocker:** structure_symmetry_class.

**Evidence route:** GAME+EXERCISE

**Build and diagnostic/data acquisition:** Use same symmetry provider; sample asymmetrical pawn structures with comparable phase/difficulty.

**Eligibility, denominator or falsifier:** Avoid double counting uncertain symmetry; compare only supported cohorts.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-21-18 — Queenless positions

**Canonical FIRE (prior catalogue copy):** Includes decisions with both queens absent; stratify by remaining material and phase.

**Canonical MUST NOT FIRE (prior catalogue copy):** One queen remains, queenless automatically equated with endgame, or forced lost positions confounding comparison.

**Source blocker:** queens_on_board: one line from fen_before, but the loader does not read FENs.

**Evidence route:** GAME+EXERCISE

**Build and diagnostic/data acquisition:** Count all queens including promotions from FEN; compare queenless performance and calibrated tasks.

**Eligibility, denominator or falsifier:** Only zero queens on board; one queen absent is not queenless; control phase/material.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-21-19 — Opposite-side castling

**Canonical FIRE (prior catalogue copy):** Includes games/positions where kings have actually castled on opposite wings and this matters to attack/defense context.

**Canonical MUST NOT FIRE (prior catalogue copy):** One king not castled, kings merely on opposite sides or no relevant post-castling decisions.

**Source blocker:** castling_sides: derivable from the move history.

**Evidence route:** GAME+EXERCISE

**Build and diagnostic/data acquisition:** Replay actual castling history; exercises begin from verified opposite-side castle histories or explicitly authored scenarios.

**Eligibility, denominator or falsifier:** Do not infer castling from king position or castling rights; scenario evidence separate.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-21-22 — Familiar versus unfamiliar openings

**Canonical FIRE (prior catalogue copy):** Includes positions with documented exposure or lack of it under a declared repertoire/history definition.

**Canonical MUST NOT FIRE (prior catalogue copy):** Transpositions mistaken for new, unknown preparation equated with unfamiliar or unequal difficulty not considered.

**Source blocker:** needs each opening's prior exposure count, in time order.

**Evidence route:** LONGITUDINAL+EXERCISE

**Build and diagnostic/data acquisition:** Track earlier exposure by canonical opening position keys; compare novel and exposed positions, including transpositions.

**Eligibility, denominator or falsifier:** Exposure is not memorization; only earlier evidence at decision time, unknown familiarity remains unknown.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-22-01 — Rating trend

**Canonical FIRE (prior catalogue copy):** A sustained directional change in same platform/pool rating across sufficient dated games.

**Canonical MUST NOT FIRE (prior catalogue copy):** One change, provisional recalibration, mixed pools or rating treated as direct skill truth.

**Source blocker:** needs the rating series over dated games.

**Evidence route:** LONGITUDINAL

**Build and diagnostic/data acquisition:** Import dated within-pool ratings; estimate robust trend with uncertainty and activity counts.

**Eligibility, denominator or falsifier:** No pooled cross-site ratings, short streaks or exercise scores as actual rating trend.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-22-02 — Rating volatility

**Canonical FIRE (prior catalogue copy):** Meaningful variability of comparable ratings or performance over time beyond trivial measurement changes.

**Canonical MUST NOT FIRE (prior catalogue copy):** Cross-pool changes, tiny sample, or inferring emotional volatility from rating alone.

**Source blocker:** needs the rating series.

**Evidence route:** LONGITUDINAL

**Build and diagnostic/data acquisition:** Estimate variation of dated rating or calibrated performance series beyond measurement noise.

**Eligibility, denominator or falsifier:** Use sufficient games and uncertainty; account for provisional ratings and pool change.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-22-03 — Rating plateau

**Canonical FIRE (prior catalogue copy):** Over sufficiently active and comparable period, rating and/or measured performance shows no meaningful progress beyond expected variation.

**Canonical MUST NOT FIRE (prior catalogue copy):** Inactivity, short streak, improvement in skills not yet reflected in rating, or changed time control.

**Source blocker:** needs the rating series.

**Evidence route:** LONGITUDINAL

**Build and diagnostic/data acquisition:** Test sustained near-zero change during active period using equivalence bounds and skill trends.

**Eligibility, denominator or falsifier:** Failure to detect improvement is not evidence of plateau; inactivity or wide intervals abstain.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-22-04 — Rating regression

**Canonical FIRE (prior catalogue copy):** A sustained meaningful decline in comparable rating/performance beyond ordinary variability.

**Canonical MUST NOT FIRE (prior catalogue copy):** Single losing streak, pool change, provisional adjustments or rating decline assumed to mean knowledge loss.

**Source blocker:** needs the rating series.

**Evidence route:** LONGITUDINAL

**Build and diagnostic/data acquisition:** Estimate meaningful negative change over adequate dated sample and confirm on later period.

**Eligibility, denominator or falsifier:** Short losing streak or rating reset not sustained regression.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-22-05 — Performance rating

**Canonical FIRE (prior catalogue copy):** A contextual estimate of results versus reliable opposition ratings for a defined period, with uncertainty.

**Canonical MUST NOT FIRE (prior catalogue copy):** All wins/losses producing unjustified precise estimate, cross-pool comparisons or tiny sample.

**Source blocker:** needs results against reliable opponent ratings.

**Evidence route:** LONGITUDINAL

**Build and diagnostic/data acquisition:** Estimate performance rating against verified opponent ratings and results with uncertainty; specify pool model.

**Eligibility, denominator or falsifier:** Sparse/extreme outcomes yield broad or one-sided estimates; bot task scores not equivalent to rating.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-22-06 — Skill-rating mismatch

**Canonical FIRE (prior catalogue copy):** A validated skill measure materially differs from benchmark for comparable rating group and time control.

**Canonical MUST NOT FIRE (prior catalogue copy):** Uncalibrated peer baseline, raw counts or mismatched player pools.

**Source blocker:** needs a peer benchmark across players; 55 users have 40+ analysed games, so the cohort exists but is not built.

**Evidence route:** HYBRID

**Build and diagnostic/data acquisition:** Build peer benchmarks by pool, rating, difficulty and time control; use independent skill assessments and game opportunities.

**Eligibility, denominator or falsifier:** Reliable deficit relative to reference; tiny peer cohort or unequal items abstain.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-22-07 — Hidden strength

**Canonical FIRE (prior catalogue copy):** A reliable measured skill exceeds comparable peer or player's own profile expectations with evidence across opportunities.

**Canonical MUST NOT FIRE (prior catalogue copy):** One brilliant move, unsound lucky win or rating itself as proof.

**Source blocker:** needs the same peer benchmark.

**Evidence route:** HYBRID

**Build and diagnostic/data acquisition:** Same peer calibration, positive skill difference on repeated independent tasks and games.

**Eligibility, denominator or falsifier:** No hidden strength from isolated successes or unvalidated scoring.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-22-08 — Primary rating bottleneck

**Canonical FIRE (prior catalogue copy):** A recurring, trainable weakness has credible high impact on lost prospects, sufficient opportunities and evidence relative to competing weaknesses.

**Canonical MUST NOT FIRE (prior catalogue copy):** Claiming causal rating impact from raw correlation or selecting most frequent harmless tag; no meaningful evidence.

**Source blocker:** waits on validated per-weakness opportunity rates.

**Evidence route:** COMPOSITE

**Build and diagnostic/data acquisition:** Rank validated trainable weaknesses by eligible frequency, severity, uncertainty and intervention evidence; targeted tests discriminate competing explanations.

**Eligibility, denominator or falsifier:** Do not claim causal rating bottleneck from correlation; correlated mistakes deduplicated; insufficient coverage yields candidate only.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-22-09 — Secondary rating bottleneck

**Canonical FIRE (prior catalogue copy):** A distinct additional trainable weakness with meaningful impact remains after separating the primary mechanism.

**Canonical MUST NOT FIRE (prior catalogue copy):** Duplicate label on same error, arbitrary rank or unsupported projected rating gain.

**Source blocker:** waits on CG-22-08.

**Evidence route:** COMPOSITE

**Build and diagnostic/data acquisition:** Rank second distinct supported weakness after grouping overlapping mechanisms; verify with diagnostic tasks.

**Eligibility, denominator or falsifier:** Cannot count same blunder family as independent bottleneck or force a second finding.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-22-10 — Rating readiness

**Canonical FIRE (prior catalogue copy):** Multiple validated skill indicators approach a defined higher-rating peer benchmark with sufficient context and stability.

**Canonical MUST NOT FIRE (prior catalogue copy):** Guaranteeing future rating, unvalidated thresholds or one skill above target.

**Source blocker:** waits on CG-22-06.

**Evidence route:** COMPOSITE

**Build and diagnostic/data acquisition:** Compare validated skills with higher-band peer distributions and unseen assessments; report conditional readiness.

**Eligibility, denominator or falsifier:** Not a rating guarantee; missing core skill evidence blocks broad claim.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-22-11 — Potential improvement range

**Canonical FIRE (prior catalogue copy):** Report a conditional scenario only when assumptions, comparable outcomes and uncertainty are supported; otherwise abstain.

**Canonical MUST NOT FIRE (prior catalogue copy):** Promised rating increase, causal claim from hypothetical error removal, or invented numeric range.

**Source blocker:** abstains by default; the contract requires supported assumptions and forbids an invented range.

**Evidence route:** LONGITUDINAL

**Build and diagnostic/data acquisition:** Build prospective outcome model with historical intervention/outcome validation and uncertainty; assess skill gaps for inputs.

**Eligibility, denominator or falsifier:** No numerical improvement range until calibrated on unseen players; exercises cannot prove future rating.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-22-12 — Cross-time-control skill transfer

**Canonical FIRE (prior catalogue copy):** Specific demonstrated skill improves in another time control after comparable opportunity/context and timing are considered.

**Canonical MUST NOT FIRE (prior catalogue copy):** Rating comparison alone, different opponent mix or claiming training causality from coincidence.

**Source blocker:** needs per-skill series by time control.

**Evidence route:** LONGITUDINAL+EXERCISE

**Build and diagnostic/data acquisition:** Track same verified skill over different time controls and matched positions; pre/post training probe independently.

**Eligibility, denominator or falsifier:** Require opportunities and changes in both contexts; rating movement alone not transfer.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-22-13 — Plateau cause candidates

**Canonical FIRE (prior catalogue copy):** During supported plateau, recurring meaningful weaknesses provide evidence-based plausible explanations to test.

**Canonical MUST NOT FIRE (prior catalogue copy):** Definitive cause without intervention evidence, arbitrary personality label or plateau not established.

**Source blocker:** waits on CG-22-03.

**Evidence route:** COMPOSITE

**Build and diagnostic/data acquisition:** Use confirmed plateau and independent diagnostic evidence to prioritize plausible contributors; test with targeted intervention and follow-up.

**Eligibility, denominator or falsifier:** Do not claim causes from plateau correlation; unknown or multiple plausible explanations retained.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

## Tablebase (28)

### CG-14-02 — Distant opposition

**Canonical FIRE (prior catalogue copy):** Uses the distant king relationship to obtain favorable closer opposition or access to key squares through legal maneuver.

**Canonical MUST NOT FIRE (prior catalogue copy):** Kings aligned at distance without an actual corresponding-square benefit or tactical relevance.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** ENDGAME

**Build and diagnostic/data acquisition:** Playable distant-opposition positions; select king move, then play against best defense; track opposition and access to key squares.

**Eligibility, denominator or falsifier:** Tablebase result plus distance/tempo mechanism; mere kings aligned not success.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-14-03 — Triangulation

**Canonical FIRE (prior catalogue copy):** A king or piece executes a maneuver returning to equivalent position with changed move obligation, achieving a useful tempo gain.

**Canonical MUST NOT FIRE (prior catalogue copy):** Ordinary three-move path, repeated position without tempo change or meaningless maneuver.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** ENDGAME

**Build and diagnostic/data acquisition:** Choose and execute triangulation, returning equivalent board with changed side to move; verify opponent alternatives and result.

**Eligibility, denominator or falsifier:** Not ordinary shuffling, forced repetition or opponent cooperation.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-14-06 — Pawn races

**Canonical FIRE (prior catalogue copy):** Correctly chooses a viable promotion sequence after accounting for both sides' tempi, checks and promotion threats.

**Canonical MUST NOT FIRE (prior catalogue copy):** Counting only pawn steps, ignoring checking promotion, or race with no competing promotion threat.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** ENDGAME

**Build and diagnostic/data acquisition:** Pawn-race tasks; choose push or king action, predict promotion order and play through checks.

**Eligibility, denominator or falsifier:** Exact result and legal tempi including checks/underpromotion; naive square rule insufficient.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-14-07 — Reserve tempi

**Canonical FIRE (prior catalogue copy):** Preserves or uses a waiting pawn move that changes the relevant move obligation and outcome.

**Canonical MUST NOT FIRE (prior catalogue copy):** Any spare pawn push, tactical advance or unnecessary waiting move without tempo consequence.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** ENDGAME

**Build and diagnostic/data acquisition:** Reserve-tempo tasks; select pawn waiting move or preserve it until zugzwang matters.

**Eligibility, denominator or falsifier:** Show alternative consumes tempo and changes viable result/progress; ordinary pawn move negative.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-14-10 — Promotion races

**Canonical FIRE (prior catalogue copy):** Correctly resolves concrete competing promotion threats including underpromotion, check and resulting material.

**Canonical MUST NOT FIRE (prior catalogue copy):** Both pawns merely advanced, no race, or assuming first promotion always wins.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** ENDGAME

**Build and diagnostic/data acquisition:** Promotion race tasks with both sides threatening promotion; accept exact winning/drawing alternatives including underpromotion.

**Eligibility, denominator or falsifier:** Grade resulting legal positions not first promotion alone; verify best replies.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-14-15 — Rook behind passed pawn

**Canonical FIRE (prior catalogue copy):** Places or retains rook behind a relevant passer when this improves advancement or restraint.

**Canonical MUST NOT FIRE (prior catalogue copy):** Rigidly following the rule when side/front placement is superior, or no relevant passer.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** ENDGAME

**Build and diagnostic/data acquisition:** Rook behind passer vs alternatives; play out both attacking and defensive examples.

**Eligibility, denominator or falsifier:** Require meaningful benefit of rook placement and exact/verified outcome; rule-of-thumb exceptions included.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-14-16 — Cutting off the king

**Canonical FIRE (prior catalogue copy):** Rook or other piece denies enemy king access to key files/ranks or objective, with meaningful consequence.

**Canonical MUST NOT FIRE (prior catalogue copy):** A line the king could safely cross, harmless restriction, or no target to protect.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** ENDGAME

**Build and diagnostic/data acquisition:** Cut-off tasks; choose rook/queen line that restricts king access to required zone, then convert.

**Eligibility, denominator or falsifier:** Actual legal access restriction and consequence; merely checking or occupying a file not sufficient.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-14-17 — Checking distance

**Canonical FIRE (prior catalogue copy):** Preserves or exploits sufficient checking distance in a rook ending to prevent shelter or capture and maintain result.

**Canonical MUST NOT FIRE (prior catalogue copy):** Any long-range check, distance that does not affect defense or check that loses the game.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** ENDGAME

**Build and diagnostic/data acquisition:** Rook checking-distance tasks with close and long checking alternatives; play against king approach.

**Eligibility, denominator or falsifier:** Verify sustained checking or preserved draw; distance alone not enough.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-14-18 — Perpetual check (queen ending)

**Canonical FIRE (prior catalogue copy):** Secures or avoids a repeatable checking mechanism that holds a draw in a queen ending.

**Canonical MUST NOT FIRE (prior catalogue copy):** Temporary checks, a forced mate, or irrelevant repetition when evaluating a win.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** ENDGAME

**Build and diagnostic/data acquisition:** Queen ending perpetual-check tasks; play checking continuation against all relevant escapes.

**Eligibility, denominator or falsifier:** Sustainable draw mechanism or exact draw with verified checks; several checks alone insufficient.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-14-19 — King exposure (queen ending)

**Canonical FIRE (prior catalogue copy):** Recognizes or creates consequential queen-checking vulnerability, or safely improves king shelter.

**Canonical MUST NOT FIRE (prior catalogue copy):** Open king with no actionable checks or safe active king incorrectly labeled exposed.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** ENDGAME

**Build and diagnostic/data acquisition:** Queen ending king-shelter tasks; choose safer king square or exploit exposed king, test checks and escapes.

**Eligibility, denominator or falsifier:** Verify reduction/increase of consequential checking threats; generic king move not evidence.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-14-20 — Queen centralization

**Canonical FIRE (prior catalogue copy):** Uses queen's central placement to create meaningful checks, support or control in ending.

**Canonical MUST NOT FIRE (prior catalogue copy):** Central coordinates alone, queen exposed to tactic or equivalent edge move.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** ENDGAME

**Build and diagnostic/data acquisition:** Compare central and noncentral queen moves with legal influence and soundness; play relevant follow-up.

**Eligibility, denominator or falsifier:** Central square alone not proof; exceptions where edge queen is necessary.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-14-26 — Knight mobility

**Canonical FIRE (prior catalogue copy):** Improves knight access to useful defensive or attacking squares in an ending where restricted movement matters.

**Canonical MUST NOT FIRE (prior catalogue copy):** Raw move count, a valuable static blocker or needless relocation.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** ENDGAME

**Build and diagnostic/data acquisition:** Knight mobility task; activate knight toward relevant squares with safe routes, then play continuation.

**Eligibility, denominator or falsifier:** Useful accessible squares and outcome relevance; raw legal-move count not sufficient.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-14-27 — Knight-versus-pawn technique

**Canonical FIRE (prior catalogue copy):** Correctly stops or supports a promotion race involving knight and pawn considering tempo, corner and fork/check resources.

**Canonical MUST NOT FIRE (prior catalogue copy):** Assuming knight always stops pawn, unrelated knight maneuver or different material class.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** ENDGAME

**Build and diagnostic/data acquisition:** Knight-versus-pawn tasks with tempo, corners and forks; play against best promotion/defense.

**Eligibility, denominator or falsifier:** Correct result and verified mechanism; no simplistic distance rule.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-14-30 — Minor-piece sacrifice

**Canonical FIRE (prior catalogue copy):** Voluntarily gives bishop/knight in ending to achieve meaningful promotion, blockade or drawing payoff.

**Canonical MUST NOT FIRE (prior catalogue copy):** Forced loss, routine trade, or sacrifice with no verified compensation.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** ENDGAME

**Build and diagnostic/data acquisition:** Minor-piece sacrifice tasks for promotion, blockade or draw; include refuted sacrifices.

**Eligibility, denominator or falsifier:** Voluntary material concession and attributable goal, verify result; forced loss not sacrifice.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-14-31 — Pawn structure suitability

**Canonical FIRE (prior catalogue copy):** Chooses or exploits structure suited to remaining minor piece's real mobility and duties.

**Canonical MUST NOT FIRE (prior catalogue copy):** Generic open/closed stereotype without concrete consequences, or forced structure.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** ENDGAME

**Build and diagnostic/data acquisition:** Choose pawn structure transition suitable for remaining minor piece; compare alternative structures in playable positions.

**Eligibility, denominator or falsifier:** Reviewed structural mechanism and stable quality; bishop/knight stereotype not enough; many positions exceed oracle size.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-14-32 — Rook versus minor piece

**Canonical FIRE (prior catalogue copy):** Handles winning or drawing technique specific to rook against bishop/knight, with actual pawns and king position considered.

**Canonical MUST NOT FIRE (prior catalogue copy):** Material advantage automatically assumed won or unrelated tactic.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** ENDGAME

**Build and diagnostic/data acquisition:** Rook versus minor-piece attack/defense mini-endgames across supported material and placements.

**Eligibility, denominator or falsifier:** Grade named technique and result; material superiority alone not proof of a win.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-14-33 — Queen versus rook

**Canonical FIRE (prior catalogue copy):** Recognizes sound conversion or defensive resources specific to queen against rook, including checks and forks.

**Canonical MUST NOT FIRE (prior catalogue copy):** Automatic queen win assumption regardless of board, or queen-versus-rook trade in middlegame.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** ENDGAME

**Build and diagnostic/data acquisition:** Queen versus rook conversion and defense tasks with forks, checks, stalemate defenses.

**Eligibility, denominator or falsifier:** Verify legal play and exact outcome where supported; one successful move not mastery.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-14-35 — King activity

**Canonical FIRE (prior catalogue copy):** Uses king as effective attacking/defending piece in ending when activation is safe and meaningful.

**Canonical MUST NOT FIRE (prior catalogue copy):** King advance into checks, safe shelter required, or king moves without benefit.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** ENDGAME

**Build and diagnostic/data acquisition:** King activity tasks: choose safe activation, opposition or restriction; play out consequences.

**Eligibility, denominator or falsifier:** King safety and useful objective verified; walking forward alone not activation.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-14-37 — Distant passed pawns

**Canonical FIRE (prior catalogue copy):** Uses separated passers to divide defender's resources or create promotion threat, when distance is decisive.

**Canonical MUST NOT FIRE (prior catalogue copy):** Two passers with no relevant diversion or a single harmless passer.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** ENDGAME

**Build and diagnostic/data acquisition:** Distant passers tasks: choose and coordinate separated passers against best defense.

**Eligibility, denominator or falsifier:** Verify defender overload and actual advantage; arbitrary distant pawns not enough.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-14-38 — Tempo management

**Canonical FIRE (prior catalogue copy):** Uses move order or waiting moves to preserve critical endgame timing and result.

**Canonical MUST NOT FIRE (prior catalogue copy):** Any slow move, clock-time issue rather than board tempo, or forced sequence without choice.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** ENDGAME

**Build and diagnostic/data acquisition:** Move-order/waiting tasks where tempi change result or meaningful progress.

**Eligibility, denominator or falsifier:** Require legal alternatives and consequence; forced order and equivalent transpositions excluded.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-14-39 — Active defense

**Canonical FIRE (prior catalogue copy):** In an inferior ending, uses sound checks, threats or piece activity to hold or improve chances.

**Canonical MUST NOT FIRE (prior catalogue copy):** Unsound desperation, necessary passive fortress or activity without defensive benefit.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** ENDGAME

**Build and diagnostic/data acquisition:** Active-defense tasks with checking/counterplay and passive alternatives; play to hold.

**Eligibility, denominator or falsifier:** Sound active defense relative to position; no penalty for necessary passive defense.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-14-41 — Efficient conversion

**Canonical FIRE (prior catalogue copy):** Makes reliable progress in won endings without avoidable risk or unnecessary delay under relevant rules.

**Canonical MUST NOT FIRE (prior catalogue copy):** Deviation from fastest engine line with equally safe outcome or necessary maneuver.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** ENDGAME

**Build and diagnostic/data acquisition:** Play out exact wins versus best defense, track result preservation, DTZ-aware progress and draw risk.

**Eligibility, denominator or falsifier:** Do not equate DTZ with mate length or shortest win; no penalty for alternative reliable technique.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-14-42 — Advantage preservation (endgame)

**Canonical FIRE (prior catalogue copy):** Preserves a demonstrated meaningful edge through eligible endgame decisions.

**Canonical MUST NOT FIRE (prior catalogue copy):** Minor evaluation fluctuations, forced concession or material superiority without actual edge.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** ENDGAME

**Build and diagnostic/data acquisition:** Play endgame advantages from independently classified positions, compare before/after prospects.

**Eligibility, denominator or falsifier:** Exact WDL where available; stable nonexact edge otherwise with uncertainty; separate outcome from speed.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-14-43 — Unnecessary complications (endgame)

**Canonical FIRE (prior catalogue copy):** Chooses a substantially riskier or inferior ending continuation when a reliable simpler winning or drawing option exists.

**Canonical MUST NOT FIRE (prior catalogue copy):** Sound equivalent alternative, necessary counterplay or complexity needed to win.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** ENDGAME

**Build and diagnostic/data acquisition:** Compare reliable vs needlessly risky continuation with calibrated practical risk; play both from equivalent starts across users.

**Eligibility, denominator or falsifier:** Only genuine cost or unjustified risk with viable alternative; sound style not error.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-14-44 — Fortress defense

**Canonical FIRE (prior catalogue copy):** Builds or maintains a credible unbreakable defensive arrangement against superior material.

**Canonical MUST NOT FIRE (prior catalogue copy):** Temporary blockade, engine uncertainty alone or easily penetrated structure.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** ENDGAME

**Build and diagnostic/data acquisition:** Use reviewed fortress positions and broken-fortress negatives; choose setup and defend against systematic probes.

**Eligibility, denominator or falsifier:** Exact draw alone does not prove fortress; outside tablebase require reviewed invariant or abstain.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-14-46 — Perpetual check (draw preservation)

**Canonical FIRE (prior catalogue copy):** Finds a sustainable repeat-check resource that secures a draw in a position where loss otherwise threatens.

**Canonical MUST NOT FIRE (prior catalogue copy):** Checks that can be escaped, mere repetition not based on checks or forced win.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** ENDGAME

**Build and diagnostic/data acquisition:** Use perpetual checking draw-save tasks from worse positions; play against every relevant defense.

**Eligibility, denominator or falsifier:** Verify repeatable legal mechanism and draw preservation; optional draw from clear win separate.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-14-47 — Tablebase draw preservation

**Canonical FIRE (prior catalogue copy):** In a supported exact endgame, a legal move retains a drawable result under applicable rules; miss if moves to loss.

**Canonical MUST NOT FIRE (prior catalogue copy):** Unsupported piece count, missing castling/en passant or draw-rule state, or confusing DTZ with mate distance.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** ENDGAME

**Build and diagnostic/data acquisition:** Probe exact WDL/DTZ and actual rule history; choose move preserving draw and play relevant defense.

**Eligibility, denominator or falsifier:** Unsupported piece count, castling rights, missing rule history or unavailable tablebase abstain; exact outcome only.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-14-48 — Endgame transitions

**Canonical FIRE (prior catalogue copy):** Chooses or avoids exchanges based on resulting endgame's actual prospects and a meaningful alternative.

**Canonical MUST NOT FIRE (prior catalogue copy):** Automatically trading when ahead, material count alone or unavoidable transition.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** ENDGAME

**Build and diagnostic/data acquisition:** Offer exchanges into different resulting endings, play out or evaluate resulting position.

**Eligibility, denominator or falsifier:** Verify transition soundness and technique-specific consequence; fewer pieces alone not improvement.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

## Product (18)

### CG-23-03 — Puzzle-solving speed

**Canonical FIRE (prior catalogue copy):** Valid active time to complete an eligible task with accuracy/difficulty context.

**Canonical MUST NOT FIRE (prior catalogue copy):** Idle time, paused session, hint exposure or comparison across mismatched difficulty.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** TRAINING

**Build and diagnostic/data acquisition:** Record first-attempt active solve duration, item difficulty and pauses; compare matched items.

**Eligibility, denominator or falsifier:** Exclude interruptions and retries; speed separate from accuracy.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-23-04 — Hint dependency

**Canonical FIRE (prior catalogue copy):** Repeated use of optional hints before independent correct solution, in relevant comparable tasks.

**Canonical MUST NOT FIRE (prior catalogue copy):** Mandatory instructional hints, accidental taps, or isolated request for explanation.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** TRAINING

**Build and diagnostic/data acquisition:** Record hint requests, timing and attempts; mix tasks with optional hint.

**Eligibility, denominator or falsifier:** Hint usage among comparable offered tasks; using a teaching hint not necessarily dependency.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-23-05 — Solution dependency

**Canonical FIRE (prior catalogue copy):** Repeated revealing of answer before independently solving when independent attempt was feasible.

**Canonical MUST NOT FIRE (prior catalogue copy):** Post-solution review, tutorial demonstration or tasks with missing valid solution.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** TRAINING

**Build and diagnostic/data acquisition:** Record solution reveals, attempts and available time; distinguish assisted completion.

**Eligibility, denominator or falsifier:** Only offered exercises with genuine independent chance; lesson walkthrough not failure.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-23-06 — Guessing pattern

**Canonical FIRE (prior catalogue copy):** Repeated rapid incorrect attempts across tasks with observable retry behavior inconsistent with supported solution process.

**Canonical MUST NOT FIRE (prior catalogue copy):** One wrong answer, thoughtful failed calculation, UI error or asserting mental guessing without evidence.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** TRAINING

**Build and diagnostic/data acquisition:** Record repeated rapid incorrect choices across matched items with known timing; offer self-paced blocks.

**Eligibility, denominator or falsifier:** Label rapid-error pattern, not intent to guess; forced short timers or UI accidents excluded.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-23-07 — Puzzle difficulty readiness

**Canonical FIRE (prior catalogue copy):** Reliable independent success on current level and prerequisites supports testing next level.

**Canonical MUST NOT FIRE (prior catalogue copy):** Rating alone, assisted successes or narrow memorized set treated as readiness.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** TRAINING

**Build and diagnostic/data acquisition:** Adaptive difficulty ladder with novel calibrated items and stable independent accuracy.

**Eligibility, denominator or falsifier:** Readiness based on adequate samples and uncertainty; not one streak or assisted score.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-23-08 — Motif mastery

**Canonical FIRE (prior catalogue copy):** Repeated independent success across diverse meaningful opportunities for a specific motif, with opportunity count and context.

**Canonical MUST NOT FIRE (prior catalogue copy):** One success, repeated same puzzle, forced moves or mixing recognition and execution indiscriminately.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** TRAINING

**Build and diagnostic/data acquisition:** Use varied motif positives, hard negatives, uncued applications and delayed probes; repair mastery reducer.

**Eligibility, denominator or falsifier:** Separate recognition/execution/retention and game transfer; no mastery from repeated identical puzzle.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-23-09 — Knowledge retention

**Canonical FIRE (prior catalogue copy):** Correct independent response on delayed comparable previously learned concept, ideally novel position.

**Canonical MUST NOT FIRE (prior catalogue copy):** Immediate repetition, hints, task memorization or absent follow-up treated as failure.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** TRAINING

**Build and diagnostic/data acquisition:** Schedule delayed unseen equivalent concept checks after documented learning; record actual interval and exposure.

**Eligibility, denominator or falsifier:** Eligible delayed unassisted probes; skip not failure, immediate repetition not retention.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-23-10 — Forgetting rate

**Canonical FIRE (prior catalogue copy):** A supported decline in delayed unassisted performance on previously demonstrated concepts across intervals.

**Canonical MUST NOT FIRE (prior catalogue copy):** New harder tasks, lack of practice data, one failure or certainty about mental memory.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** TRAINING

**Build and diagnostic/data acquisition:** Estimate retention curve across randomized or comparable delay windows with exposure controls.

**Eligibility, denominator or falsifier:** Do not treat harder items or missing responses as forgetting; interval estimates only with support.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-23-11 — Relearning speed

**Canonical FIRE (prior catalogue copy):** After demonstrated decline, time/attempts needed to regain independent proficiency on comparable tasks.

**Canonical MUST NOT FIRE (prior catalogue copy):** First learning, memorized exact item, or improvement after hints only.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** TRAINING

**Build and diagnostic/data acquisition:** After verified retention loss, record independent attempts/time to regain defined proficiency on novel items.

**Eligibility, denominator or falsifier:** No relearning claim without prior acquisition and loss; assisted steps separate.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-23-12 — Spaced repetition effectiveness

**Canonical FIRE (prior catalogue copy):** Delayed independent retention improves following defined spaced practice compared with credible baseline or comparison.

**Canonical MUST NOT FIRE (prior catalogue copy):** Immediate quiz improvement, uncontrolled claim of causal effect, or same-item memorization.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** TRAINING

**Build and diagnostic/data acquisition:** Compare spaced practice vs matched alternative schedule with equivalent exposure and delayed novel assessment.

**Eligibility, denominator or falsifier:** Randomize where feasible; observational association separate from causal effectiveness.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-23-13 — Training consistency

**Canonical FIRE (prior catalogue copy):** Records meaningful completed practice across defined time intervals.

**Canonical MUST NOT FIRE (prior catalogue copy):** App opens, idle session, duplicated events or schedule absence labeled laziness.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** TRAINING

**Build and diagnostic/data acquisition:** Record completed meaningful sessions over active calendar and agreed schedule.

**Eligibility, denominator or falsifier:** No punishment for inactivity or skipped voluntary tasks; distinguish event counts from quality.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-23-14 — Training adherence

**Canonical FIRE (prior catalogue copy):** Completes agreed assigned tasks within relevant plan period; distinguish skipped, rescheduled and unavailable.

**Canonical MUST NOT FIRE (prior catalogue copy):** Unassigned work, changed plan, unavailable exercise or interpreting noncompletion as motivation.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** TRAINING

**Build and diagnostic/data acquisition:** Persist accepted plan, due windows, completed/skipped/rescheduled states.

**Eligibility, denominator or falsifier:** Denominator agreed due tasks, not all offered recommendations; preserve opt-out.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-23-15 — Training avoidance

**Canonical FIRE (prior catalogue copy):** Repeatedly skips or substitutes a specific available assigned category relative to other categories, with opportunity to complete.

**Canonical MUST NOT FIRE (prior catalogue copy):** One skipped task, inaccessible lesson, schedule change or assuming emotional avoidance.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** TRAINING

**Build and diagnostic/data acquisition:** Record opportunities offered and choices, compare optional categories controlling difficulty/time and recommendation placement.

**Eligibility, denominator or falsifier:** Non-exposure not avoidance; insufficient time and inaccessible task excluded.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-23-16 — Challenge avoidance

**Canonical FIRE (prior catalogue copy):** Repeatedly chooses substantially easier available tasks despite demonstrated readiness for harder ones.

**Canonical MUST NOT FIRE (prior catalogue copy):** Warm-up, review, accessibility need, assigned remediation or no harder task offered.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** TRAINING

**Build and diagnostic/data acquisition:** Offer matched easy and appropriately challenging tasks with explicit choice; record accepted selection.

**Eligibility, denominator or falsifier:** Only when readiness supported; choosing easy task for warmup or low time not weakness.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-23-17 — Difficulty tolerance

**Canonical FIRE (prior catalogue copy):** Continues or returns to appropriately challenging tasks after setbacks; report persistence behavior.

**Canonical MUST NOT FIRE (prior catalogue copy):** Forced continuation, long idle time, healthy stopping or personality claims from one session.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** TRAINING

**Build and diagnostic/data acquisition:** Track retries, voluntary return and persistence after failure on comparable challenging items.

**Eligibility, denominator or falsifier:** Respect stopping choice; no inference from app exit or forced retries.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-23-18 — Real-game skill transfer

**Canonical FIRE (prior catalogue copy):** Targeted independently assessed skill improves in comparable actual game opportunities after practice.

**Canonical MUST NOT FIRE (prior catalogue copy):** Puzzle score alone, changed opponent mix, exact repeated positions or claiming causal improvement without comparison.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** HYBRID

**Build and diagnostic/data acquisition:** Train specified concept, run unseen mixed assessments, then compare matched opportunities in later real games.

**Eligibility, denominator or falsifier:** Exercise gains alone not game transfer; adjust for difficulty, exposure, time and other training.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-23-19 — Training-to-rating relationship

**Canonical FIRE (prior catalogue copy):** Supported time-ordered association of specific training activity and same-pool performance/rating changes.

**Canonical MUST NOT FIRE (prior catalogue copy):** Guaranteed causation, mixed pools, short rating streak or concurrent changes ignored.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** LONGITUDINAL

**Build and diagnostic/data acquisition:** Link verified training events to dated ratings in same pool, model association with activity and uncertainty.

**Eligibility, denominator or falsifier:** No causal claim from temporal co-movement; no forecast without validation.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-23-20 — Coaching recommendation effectiveness

**Canonical FIRE (prior catalogue copy):** A targeted recommendation is followed and the specific weakness improves on independent comparable opportunities; causal evidence labeled separately.

**Canonical MUST NOT FIRE (prior catalogue copy):** Completion alone, unrelated rating rise, no follow-up opportunity or regression to mean ignored.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** HYBRID

**Build and diagnostic/data acquisition:** Log recommendation, acceptance, delivery, completion, target metric and follow-up; compare against baseline/control where feasible.

**Eligibility, denominator or falsifier:** Association unless causal design supports it; no benefit from satisfaction or completion alone.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

## Unproven (10)

### CG-08-20 — Zwischenzug / in-between move

**Canonical FIRE (prior catalogue copy):** Interrupts an expected immediate continuation such as recapture with a forcing or urgent intermediate move that improves the outcome before resuming or resolving the sequence.

**Canonical MUST NOT FIRE (prior catalogue copy):** Any check before capture, ordinary move order with no expected continuation, or an intermediate move that does not improve matters.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** VALIDATE+EXERCISE

**Build and diagnostic/data acquisition:** Reuse existing zwischenzug; test legal normal recaptures vs consequential in-between moves, verify payoff through best defense.

**Eligibility, denominator or falsifier:** Independent labelled positives and hard negatives; no arbitrary check qualifies.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-10-07 — Opening trap vulnerability

**Canonical FIRE (prior catalogue copy):** Enters a recognizable forcing trap despite an available sound avoidance move; trap mechanism accounts for disadvantage.

**Canonical MUST NOT FIRE (prior catalogue copy):** Any opening inaccuracy, speculative trap requiring cooperation, or justified entry with sufficient compensation.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** VALIDATE+EXERCISE

**Build and diagnostic/data acquisition:** Reuse existing trap vulnerability; play unlabelled opening traps and sound lookalikes with verified refutations.

**Eligibility, denominator or falsifier:** Avoidable loss attributable to trap, not later blunder; real-game claims separate.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-10-09 — Development delay

**Canonical FIRE (prior catalogue copy):** Postpones useful safe development in the opening despite opportunity and incurs meaningful loss of activity or safety.

**Canonical MUST NOT FIRE (prior catalogue copy):** Forced tactical action, sound pawn break, deliberate opening plan or no useful development move available.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** VALIDATE+EXERCISE

**Build and diagnostic/data acquisition:** Reuse existing development detector; test sound development opportunities, forced defense and tactical exceptions.

**Eligibility, denominator or falsifier:** No generic development delay when sound alternative or useful already-developed piece.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-10-13 — Castling delay

**Canonical FIRE (prior catalogue copy):** Leaves king in a concretely vulnerable center while safe castling or another protective option is available; delay matters.

**Canonical MUST NOT FIRE (prior catalogue copy):** King safe in center, castling illegal/unsafe, sound tactical priority or chosen alternative king safety.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** VALIDATE+EXERCISE

**Build and diagnostic/data acquisition:** Test castling availability, urgency and sound timing on reviewed boards; exercise asks actual move and optional reason.

**Eligibility, denominator or falsifier:** Legal castling alone not obligatory; castle into danger and necessary delay controls.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-10-15 — Center neglect

**Canonical FIRE (prior catalogue copy):** Fails to address meaningful central control/occupation when a safe useful option exists and omission has positional cost.

**Canonical MUST NOT FIRE (prior catalogue copy):** Hypermodern strategy, sound flank play, or center controlled by pieces rather than pawns.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** VALIDATE+EXERCISE

**Build and diagnostic/data acquisition:** Test central control opportunities using real central value and relevant consequence; mixed opening tasks.

**Eligibility, denominator or falsifier:** Flank play that is sound, forced defense and irrelevant centre pressure negative.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-14-24 — Wrong-colored bishop and rook pawn

**Canonical FIRE (prior catalogue copy):** Identifies theoretical draw or defensive route when bishop cannot control rook-pawn promotion corner and king can reach it.

**Canonical MUST NOT FIRE (prior catalogue copy):** King unable to reach corner, wrong pawn file, bishop matching corner or extra material changing result.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** VALIDATE+ENDGAME

**Build and diagnostic/data acquisition:** Verify wrong-colour bishop/rook-pawn corner with legal king access and exact outcome; play winning exceptions and draws.

**Eligibility, denominator or falsifier:** Colour mismatch alone not sufficient; defender cannot reach corner in some wins.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-14-34 — Rook and pawn versus rook

**Canonical FIRE (prior catalogue copy):** In relevant material class, chooses sound conversion/defense moves that preserve result or meaningful progress.

**Canonical MUST NOT FIRE (prior catalogue copy):** Presence of class alone, automatic win because extra pawn, or tactical event unrelated to rook-ending technique.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** VALIDATE+ENDGAME

**Build and diagnostic/data acquisition:** Reuse rook-pawn-rook prover; playable Lucena/Philidor and noncanonical examples, grade exact result plus technique.

**Eligibility, denominator or falsifier:** Do not count generic preserved WDL as mastery of a named method.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-14-40 — Winning endgame conversion

**Canonical FIRE (prior catalogue copy):** An established winning ending is maintained and converted through meaningful independent choices.

**Canonical MUST NOT FIRE (prior catalogue copy):** Already forced mate with no skill test, timeout-only win, or unclear theoretical result classified as certain.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** VALIDATE+ENDGAME

**Build and diagnostic/data acquisition:** Audit winning endgame conversion episodes against tablebases and reviewed games, with playable controlled starts.

**Eligibility, denominator or falsifier:** Separate board conversion from timeout, resignation ambiguity and opponent gifts.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-23-01 — Puzzle accuracy

**Canonical FIRE (prior catalogue copy):** A completed valid puzzle attempt is correct or incorrect against accepted sound solutions; report first and assisted attempts separately.

**Canonical MUST NOT FIRE (prior catalogue copy):** Invalid puzzle, alternative correct solution marked wrong, or counting revealed answer as unassisted success.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** VALIDATE+TRAINING

**Build and diagnostic/data acquisition:** Audit actual puzzle completion logic with multiple accepted moves and retries; record first/assisted attempts independently.

**Eligibility, denominator or falsifier:** Known fixture correct/incorrect/hint/skip sequences; no completed task automatically equals independent solve.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-23-02 — First-attempt accuracy

**Canonical FIRE (prior catalogue copy):** First unassisted submitted solution to a new or explicitly fresh task is correct.

**Canonical MUST NOT FIRE (prior catalogue copy):** Retries, hints, known memorized puzzle or UI misclick treated as knowledge failure without confirmation.

**Source blocker:** _no specific blocker is recorded yet_

**Evidence route:** VALIDATE+TRAINING

**Build and diagnostic/data acquisition:** Audit first-attempt correctness against item versions and prior exposure, including resumed sessions.

**Eligibility, denominator or falsifier:** Retries and hints cannot be first unassisted success; prior memorization tracked.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

## Data (3)

### CG-06-14 — Draw acceptance tendency

**Canonical FIRE (prior catalogue copy):** Repeated identifiable draw offers accepted or rejected in context of position, clock and event goals.

**Canonical MUST NOT FIRE (prior catalogue copy):** Automatic repetition, stalemate, missing offer records or a draw result alone.

**Source blocker:** needs draw offers, which we do not capture: 0 of 300 sampled PGNs mention one (prod, 2026-12-01). The import would have to record them before this row can exist.

**Evidence route:** DATA+EXERCISE

**Build and diagnostic/data acquisition:** Capture actual draw offers, response, position, clocks, objective and time; optionally present explicit draw-offer scenario vs bot.

**Eligibility, denominator or falsifier:** Only actual offers count real draw acceptance rate; scenario preference not historical behavior.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-21-20 — Tournament performance

**Canonical FIRE (prior catalogue copy):** Includes verified tournament games with event format and known context.

**Canonical MUST NOT FIRE (prior catalogue copy):** Rated games assumed tournament, unknown standings used for pressure claims or mix of incompatible events.

**Source blocker:** needs a tournament flag, which 0% of 26,476 games carry (prod, 2026-12-01). An import change, not an algorithm.

**Evidence route:** DATA

**Build and diagnostic/data acquisition:** Import verified tournament flag, event context and rating pool; compare same time control and difficulty. Optional tournament-format tasks separate.

**Eligibility, denominator or falsifier:** No tournament inference from date, streak or user rating; absent event metadata is unknown.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.

### CG-21-21 — Casual versus rated

**Canonical FIRE (prior catalogue copy):** Includes games with verified rated/casual metadata, comparing matched contexts and pool availability.

**Canonical MUST NOT FIRE (prior catalogue copy):** Unknown game status, bots mixed with humans or interpreting differences as effort without evidence.

**Source blocker:** needs a rated/casual flag, which 0% of 26,476 games carry (prod, 2026-12-01). An import change, not an algorithm.

**Evidence route:** DATA

**Build and diagnostic/data acquisition:** Import authoritative rated/casual status; compare matched game cohorts, optionally private practice rounds.

**Eligibility, denominator or falsifier:** Cannot infer status from rating delta or bot play; no replacement by exercise scores.

**Implementation check:** define the exact per-outcome eligible unit and numerator, independently verify item/fixture and grading, execute appropriate synthetic and real-world validation; preserve missing data and uncertainty. Do not use exercise-only evidence to claim actual historical behavior.
