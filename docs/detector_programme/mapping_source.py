"""Authored mapping of every built detector id onto the canonical 523.

THIS FILE IS THE JUDGEMENT. The generator beside it joins these rows to hard
evidence -- registry grade, stored volume, call-graph reachability -- and emits
the CSVs. Keeping the two apart means a number in a CSV is either measured or
authored, never a blend of the two, and the authored half can be corrected
without re-deriving anything.

FIELD MEANINGS
  canonical      one or more CG ids. Many-to-many is expected and supported:
                 one implementation may serve several canonical rows, and a
                 canonical row may need several implementations.
  klass          one of CLASSES below.
  alignment      full | partial | narrower | wider | wrong | unknown
                 measured against the row's FIRE and MUST NOT FIRE clauses.
  outcomes       which of recognition/execution/prevention/retention (or the
                 row's own outcome set) this implementation supplies.
  missing        the outcomes it does not supply.
  fp             known false positives, from measurement where one exists.
  disposition    what should happen to it.
  changes        what it would take to reach its disposition.
"""

CLASSES = (
    "complete_canonical",          # fully implements one canonical row
    "partial_canonical",           # implements part of one row
    "shared_multi_detector",       # one implementation, several canonical rows
    "supporting_primitive",        # a measurement other detectors build on
    "validation_infrastructure",   # proves/limits claims, not a detector
    "projection_infrastructure",   # delivers claims to a surface
    "duplicate",                   # a second implementation of a covered row
    "outside_catalogue",           # genuine detector, no canonical row
    "semantically_incorrect",      # fires on the wrong thing
    "unresolved",                  # needs Mohit's decision
)

# ---------------------------------------------------------------- tactical --
ROWS = [
 dict(qid="gap:missed_tactic:fork_opportunity",
      canonical=["CG-08-01", "CG-08-02", "CG-08-03", "CG-08-04", "CG-08-05"],
      klass="shared_multi_detector", alignment="partial",
      outcomes=["recognition"],
      missing=["execution", "prevention", "retention"],
      code="services/tactic_opportunity.py:fork_moves; services/tactic_payoff.py",
      behaviour="Counts fork CHANCES per move (eligible) and whether the player "
                "took one (fires); coachable adds an engine error witness.",
      fp="Precision unmeasured. Geometry caps recall at 71.3%; 4.6% of "
         "geometry hits return a negative 3-ply floor.",
      disposition="keep; split per piece-type if per-motif rates are wanted",
      changes="execution/prevention/retention outcomes; reviewed precision packet",
      ),
 dict(qid="gap:missed_tactic:missed_fork", canonical=["CG-08-01"],
      klass="duplicate", alignment="partial", outcomes=["recognition"],
      missing=["execution", "prevention", "retention"],
      code="services/detector_quality.py (PLAN); tactic_tags",
      behaviour="Labels a fork that was missed. No denominator.",
      fp="Precision 364/364 reviewed; recall 65.1%.",
      disposition="merge with fork_opportunity as its label half",
      changes="declare one of the two the owner of CG-08-01 recognition",
      ),
 dict(qid="gap:missed_tactic:skewer_opportunity", canonical=["CG-08-09"],
      klass="partial_canonical", alignment="full", outcomes=["recognition"],
      missing=["execution", "prevention", "retention"],
      code="services/tactic_opportunity.py:skewer_moves, "
           "skewer_rear_is_a_real_piece; aligned_tactic_puzzle_proof.py",
      behaviour="Counts skewer chances; requires a created alignment and a "
                "rear piece worth >=300cp before any payoff is computed.",
      fp="v4 overclaimed on 58.0% of fires (pawn rear man); fixed in v5. "
         "Protected-rear and refuted-mechanism exclusions NOT yet implemented.",
      disposition="keep; complete the MUST-NOT-FIRE clauses",
      changes="exclude protected rear target and refuted mechanism; "
              "reviewed precision packet",
      ),
 dict(qid="gap:missed_tactic:missed_skewer", canonical=["CG-08-09"],
      klass="duplicate", alignment="partial", outcomes=["recognition"],
      missing=["execution", "prevention", "retention"],
      code="services/detector_quality.py (PLAN)",
      behaviour="Labels a missed skewer.", fp="unmeasured",
      disposition="merge with skewer_opportunity",
      changes="declare one owner of CG-08-09 recognition",
      ),
 dict(qid="gap:missed_tactic:missed_pin", canonical=["CG-08-07", "CG-08-08"],
      klass="semantically_incorrect", alignment="wrong", outcomes=[],
      missing=["recognition", "execution", "prevention", "retention"],
      code="services/shape_detectors.py:detect_pin",
      behaviour="Reports pins standing on the board; executing_move is None on "
                "every event, so it cannot say which move creates one.",
      fp="388 of 1,457 stored missed_pin labels rested on a line the front "
         "piece could simply break (front_can_break_alignment).",
      disposition="rebuild on verify_created_alignment",
      changes="creating-side enumeration; a payoff notion that is not "
              "material-in-three-plies (pin pays later)",
      ),
 dict(qid="gap:missed_tactic:mate_in_one", canonical=["CG-09-01"],
      klass="complete_canonical", alignment="full", outcomes=["recognition"],
      missing=["execution", "prevention", "retention"],
      code="services/tactic_opportunity.py:mate_in_one_moves",
      behaviour="Exact: board.is_checkmate() after each legal move.",
      fp="None possible - it is exact, not a heuristic.",
      disposition="promote on a reviewed packet",
      changes="precision packet only; the arithmetic cannot be wrong",
      ),
 dict(qid="gap:missed_tactic:free_material", canonical=["CG-20-03"],
      klass="partial_canonical", alignment="partial", outcomes=["recognition"],
      missing=["execution"],
      code="services/tactic_opportunity.py:free_material_moves; "
           "free_piece_puzzle_proof.py",
      behaviour="Counts safe material-gain chances and whether taken.",
      fp="Precision unmeasured. Poisoned-capture exclusion relies on the "
         "prover's SEE, not on a separate check.",
      disposition="keep; reviewed packet",
      changes="precision packet; verify the poisoned-capture exclusion",
      ),
 dict(qid="gap:missed_tactic:missed_discovered_attack", canonical=["CG-08-10"],
      klass="partial_canonical", alignment="unknown", outcomes=["recognition"],
      missing=["execution", "prevention", "retention"],
      code="services/shape_detectors.py:detect_hidden_attack",
      behaviour="Reports a friendly slider with an own blocker and an enemy "
                "target behind.",
      fp="Never measured against the canonical exclusions (line opened with "
         "no viable target; capture of the blocker is a separate motif).",
      disposition="measure before anything else",
      changes="recall/precision against Lichess discoveredAttack",
      ),
 dict(qid="gap:piece_safety:trapped_piece_exact", canonical=["CG-08-24"],
      klass="partial_canonical", alignment="unknown", outcomes=["recognition"],
      missing=["execution", "prevention", "retention"],
      code="services/detector_quality.py (SHADOW); 150 stored documents",
      behaviour="Flags a piece with no satisfactory escape.",
      fp="unmeasured; canonical excludes escape-via-exchange and viable "
         "counterattack, neither of which is known to be checked",
      disposition="measure the exclusions",
      changes="test against CG-08-24 MUST NOT FIRE list",
      ),
 dict(qid="tactic:remove_defender_with_stored_payoff", canonical=["CG-08-18"],
      klass="partial_canonical", alignment="partial", outcomes=["execution"],
      missing=["recognition", "prevention", "retention"],
      code="services/detector_quality.py (SHADOW)",
      behaviour="Removal of defender, payoff walked along the engine's stored "
                "line.",
      fp="Stored line present on only 30.9% of moves, so coverage is "
         "structurally capped, not precision-limited.",
      disposition="re-base on tactic_payoff (engine-free)",
      changes="replace stored-line payoff with the exhaustive floor",
      ),
 dict(qid="tactic:fork_with_stored_payoff", canonical=["CG-08-01"],
      klass="duplicate", alignment="partial", outcomes=["execution"],
      missing=["recognition", "prevention", "retention"],
      code="services/fork_puzzle_proof.py",
      behaviour="Fork proof via the engine's stored line.",
      fp="Converted 0 of 120 already-tagged positions when the line was absent.",
      disposition="supersede with tactic_payoff; keep as the execution half",
      changes="re-base on the board-only floor",
      ),
 dict(qid="tactic:aligned_with_stored_payoff",
      canonical=["CG-08-07", "CG-08-08", "CG-08-09"],
      klass="shared_multi_detector", alignment="partial", outcomes=["execution"],
      missing=["recognition", "prevention", "retention"],
      code="services/aligned_tactic_puzzle_proof.py",
      behaviour="Pin/skewer created-alignment proof with stored-line payoff; "
                "carries front_can_break_alignment, the exclusion that 388 of "
                "1,457 missed_pin labels failed.",
      fp="One known: a position its own gold calls a skewer returns "
         "discovered_attack (test_aligned_payoff_caption_authorization, "
         "failing since at least 2026-11-25).",
      disposition="keep; it is the creating-side primitive for pin and skewer",
      changes="fix the skewer/discovered_attack mislabel; engine-free payoff",
      ),
 dict(qid="tactic:discovered_attack_with_stored_payoff", canonical=["CG-08-10"],
      klass="duplicate", alignment="partial", outcomes=["execution"],
      missing=["recognition", "prevention", "retention"],
      code="services/discovered_attack_puzzle_proof.py",
      behaviour="Discovered attack with stored-line payoff.",
      fp="unmeasured", disposition="re-base on tactic_payoff",
      changes="engine-free payoff", ),
 dict(qid="tactic:free_piece_exact", canonical=["CG-08-25", "CG-20-01"],
      klass="shared_multi_detector", alignment="partial",
      outcomes=["recognition"], missing=["execution"],
      code="services/free_piece_puzzle_proof.py (CAPTION)",
      behaviour="Exact free-piece proof; 99.6% on Lichess.",
      fp="Measured; the strongest-validated detector in the system.",
      disposition="keep; model for the rest",
      changes="none for CG-08-25; CG-20-01 needs the avoidability clause",
      ),
 dict(qid="tactic:back_rank_mate_exact", canonical=["CG-09-05"],
      klass="partial_canonical", alignment="unknown", outcomes=["recognition"],
      missing=["execution", "prevention", "retention"],
      code="services/back_rank_mate_puzzle_proof.py (SHADOW)",
      behaviour="Back-rank mate proof.", fp="unmeasured",
      disposition="measure", changes="recall/precision packet", ),
 dict(qid="tactic:forced_mate_exact", canonical=["CG-09-27", "CG-09-02",
                                                 "CG-09-03", "CG-09-04"],
      klass="shared_multi_detector", alignment="partial",
      outcomes=["recognition"], missing=["execution"],
      code="services/forced_mate_puzzle_proof.py (CAPTION)",
      behaviour="Verified forced mate; depth distinguishes CG-09-02..04.",
      fp="measured 100% on Lichess forced-mate themes",
      disposition="keep; split by depth to serve CG-09-02/03/04 separately",
      changes="emit mate depth so the three canonical rows separate", ),
 dict(qid="gap:king_safety:allowed_mate_exact", canonical=["CG-09-28"],
      klass="partial_canonical", alignment="unknown", outcomes=["recognition"],
      missing=[], code="services/detector_quality.py (SHADOW)",
      behaviour="A forced mate against the player becomes available.",
      fp="unmeasured; canonical excludes 'mate already unavoidable' and "
         "duplicate events per forced reply",
      disposition="measure the two exclusions", changes="dedupe test", ),
 dict(qid="gap:missed_tactic:missed_mate", canonical=["CG-09-27"],
      klass="duplicate", alignment="partial", outcomes=["recognition"],
      missing=[], code="services/detector_quality.py (PLAN)",
      behaviour="Labels a missed forced mate.", fp="unmeasured",
      disposition="merge with tactic:forced_mate_exact",
      changes="one owner for CG-09-27", ),
 dict(qid="shape:pin", canonical=["CG-08-07", "CG-08-08"],
      klass="supporting_primitive", alignment="narrower", outcomes=[],
      missing=["recognition", "execution", "prevention", "retention"],
      code="services/shape_detectors.py:detect_pin",
      behaviour="Board geometry only; executing_move None on every event. "
                "Fires on 72 of 120 Lichess pin puzzles.",
      fp="Does not separate absolute (CG-08-07) from relative (CG-08-08).",
      disposition="keep as a primitive; it is not a detector",
      changes="label absolute vs relative; creating-side via "
              "verify_created_alignment", ),
 dict(qid="shape:skewer", canonical=["CG-08-09"],
      klass="supporting_primitive", alignment="narrower", outcomes=[],
      missing=["recognition", "execution", "prevention", "retention"],
      code="services/shape_detectors.py:detect_skewer",
      behaviour="Board geometry only. Fires on 72 of 1,200 Lichess skewer "
                "puzzles and offers an executing move on 0.",
      fp="n/a - it makes no claim",
      disposition="keep as a primitive, superseded for detection by "
                  "skewer_opportunity",
      changes="none", ),
 dict(qid="shape:free_piece", canonical=["CG-08-25"],
      klass="supporting_primitive", alignment="partial", outcomes=[],
      missing=["recognition", "execution", "prevention", "retention"],
      code="services/shape_detectors.py:detect_free_piece",
      behaviour="Undefended enemy man with a legal capture.",
      fp="Canonical excludes an undefended piece that cannot be exploited; "
         "the primitive does not check exploitability.",
      disposition="keep as a primitive", changes="none", ),
 dict(qid="gap:piece_safety:destination_safety_exact", canonical=["CG-20-01"],
      klass="partial_canonical", alignment="partial",
      outcomes=["recognition"], missing=[],
      code="services/destination_safety_detector.py (PLAN); 115,647 eligible "
           "decisions, 6,327 fires",
      behaviour="Did the piece land on a square the opponent can take it on. "
                "The only detector with a real opportunity denominator.",
      fp="Reviewed to PLAN grade. Canonical CG-20-01 additionally requires "
         "'with a sound safety alternative'; whether that is enforced is "
         "NOT verified.",
      disposition="keep; verify the avoidability clause",
      changes="confirm a safe alternative existed before firing", ),
 dict(qid="gap:piece_safety:simple_hang", canonical=["CG-20-01"],
      klass="duplicate", alignment="partial", outcomes=["recognition"],
      missing=[], code="services/detector_quality.py (CAPTION)",
      behaviour="Simple hanging piece.",
      fp="One known: test_simple_hang_caption_authorization fails "
         "(pre-existing since at least 650c13cb).",
      disposition="resolve against destination_safety_exact; two detectors "
                  "own CG-20-01",
      changes="declare one owner", ),
 dict(qid="gap:piece_safety:tactical_seq_loss", canonical=["CG-20-09"],
      klass="partial_canonical", alignment="unknown", outcomes=["recognition"],
      missing=[], code="services/detector_quality.py (CAPTION)",
      behaviour="Material lost to a multi-move sequence.",
      fp="unmeasured", disposition="measure", changes="precision packet", ),
 dict(qid="gap:king_safety:ignored_king_attack", canonical=["CG-03-07"],
      klass="partial_canonical", alignment="partial", outcomes=["recognition"],
      missing=[], code="services/detector_quality.py (PLAN)",
      behaviour="Player ignored an actionable king threat.",
      fp="unmeasured against CG-03-07's 'harmless checks / decorative "
         "geometry' exclusions",
      disposition="measure the exclusions", changes="precision packet", ),
 # ------------------------------------------------------------ behavioural --
 dict(qid="gap:time_management:time_pressure_blunder", canonical=["CG-03-01"],
      klass="partial_canonical", alignment="partial", outcomes=["recognition"],
      missing=[],
      code="move_observations.time_flag; 1,990 stored fires",
      behaviour="A blunder made on a low clock.",
      fp="CG-03-01 requires comparison against the player's own comparable "
         "decisions WITH adequate time. The stored flag is absolute, not "
         "comparative, so it cannot establish 'collapse'.",
      disposition="rebuild comparatively", changes="matched-context baseline", ),
 dict(qid="gap:time_management:slow_paralysis", canonical=["CG-01-12",
                                                           "CG-02-12"],
      klass="shared_multi_detector", alignment="partial",
      outcomes=["recognition"], missing=[],
      code="move_observations.time_flag; 443 stored fires",
      behaviour="Disproportionate time on a decision.",
      fp="Does not separate hesitation on a ROUTINE position (CG-01-12) from "
         "overthinking generally (CG-02-12).",
      disposition="split", changes="position-difficulty control", ),
 dict(qid="gap:time_management:chronic_timeout", canonical=["CG-18-11"],
      klass="partial_canonical", alignment="partial", outcomes=["recognition"],
      missing=[], code="services/detector_quality.py (PLAN)",
      behaviour="Repeated time losses.",
      fp="CG-18-11 excludes a board already lost and unknown termination; "
         "not verified that either is checked.",
      disposition="verify exclusions", changes="termination-reason check", ),
 # ------------------------------------------------- validation / projection --
 dict(qid="review:board_transformation_causal_proof", canonical=[],
      klass="validation_infrastructure", alignment="n/a", outcomes=[],
      missing=[], code="scripts/build_board_transformation_pre_promotion_packet.py",
      behaviour="Proves a claimed board transformation before a caption may "
                "assert it.",
      fp="n/a", disposition="keep; it is a gate, not a detector",
      changes="none", ),
 dict(qid="review:endgame_geometry_causal_proof", canonical=[],
      klass="validation_infrastructure", alignment="n/a", outcomes=[],
      missing=[], code="scripts/build_endgame_geometry_pre_promotion_packet.py",
      behaviour="Endgame geometry proof gate.", fp="n/a",
      disposition="keep", changes="none", ),
 dict(qid="review:forcing_tempo_causal_proof", canonical=[],
      klass="validation_infrastructure", alignment="n/a", outcomes=[],
      missing=[], code="scripts/build_forcing_tempo_causal_pre_promotion_packet.py",
      behaviour="Forcing/tempo causal proof gate.", fp="n/a",
      disposition="keep", changes="none", ),
 dict(qid="review:target_line_causal_proof", canonical=[],
      klass="validation_infrastructure", alignment="n/a", outcomes=[],
      missing=[], code="scripts/build_target_line_causal_pre_promotion_packet.py",
      behaviour="Target-line causal proof gate.", fp="n/a",
      disposition="keep", changes="none", ),
 dict(qid="review:verified_single_game_cause", canonical=["CG-22-13"],
      klass="validation_infrastructure", alignment="partial", outcomes=[],
      missing=[], code="scripts/build_verified_single_game_cause_promotion_packet.py",
      behaviour="Verifies a single-game cause claim.",
      fp="n/a", disposition="keep; also serves CG-22-13 evidence",
      changes="none", ),
 dict(qid="review:exact_endgame_result_change", canonical=["CG-14-47"],
      klass="validation_infrastructure", alignment="partial", outcomes=[],
      missing=[], code="services/detector_quality.py (CAPTION)",
      behaviour="Exact endgame result change, tablebase-adjudicated.",
      fp="Tablebase is NOT installed (/opt/chessguru/human_chess empty), so "
         "this cannot currently adjudicate anything.",
      disposition="blocked by dependency", changes="install Syzygy 3-4-5", ),
]

# Everything not authored above is emitted as `unresolved` by the generator,
# which is the honest default: it means nobody has decided, not that it is
# absent.
