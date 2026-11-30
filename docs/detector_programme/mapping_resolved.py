"""The 41 ids Phase 0 first emitted as `unresolved`, now resolved.

THE FINDING THAT RESOLVES MOST OF THEM. All 48 concept detectors are driven by
`coach_memory.record_concept_applications_from_game`, which is called by
`scripts/backfill_concept_detectors.py` and by the tests -- and by NO
production code path. Its only mention in `routes/coach_play.py` sits inside a
comment. `coach_memory` carries 0 documents with `skill_grades`, and
`user_concept_understanding` carries 0 documents under any of these ids.

So these are not unmeasured detectors. They are detectors whose RECORDER IS
UNWIRED. Eight of them sit at CAPTION grade, meaning the quality gate would
let them speak and they have never had anything to say. That is a wiring
defect, not a measurement one, and it has one shared disposition.
"""

UNWIRED = ("48 concept detectors run through "
           "coach_memory.record_concept_applications_from_game, which no "
           "production path calls. Zero stored outcomes anywhere.")
WIRE = "wire the recorder into the analysis path and PWC, then measure"


def _concept(qid, canonical, what):
    return dict(
        qid=qid, canonical=canonical, klass="partial_canonical",
        alignment="unknown", outcomes=[],
        missing=["recognition", "execution"],
        code="services/concept_detectors/ (registry.all_detectors); "
             "runner at concept_detectors/_runner.py",
        behaviour=what + " Emits applied/wrong per eligible move.",
        fp=UNWIRED, disposition=WIRE,
        changes="wire the recorder; then recall/precision against the "
                "canonical FIRE and MUST NOT FIRE clauses")


def _curriculum(qid):
    return dict(
        qid=qid, canonical=[], klass="projection_infrastructure",
        alignment="n/a", outcomes=[], missing=[],
        code="services/detector_quality.py; curriculum content gating",
        behaviour="Authorises a curriculum position or decision to be taught. "
                  "Measures content readiness, not the player.",
        fp="n/a - it makes no claim about a player",
        disposition="keep as projection infrastructure; not a canonical row",
        changes="none")


def _brain(qid, cg, what):
    return dict(
        qid=qid, canonical=[cg], klass="duplicate", alignment="unknown",
        outcomes=[], missing=["recognition", "execution"],
        code="services/chess_brain/detector_registry.py",
        behaviour=what,
        fp="The chess_brain registry has produced zero stored output ever; "
           "nothing dispatches it. A second implementation of a row that "
           "already has a live owner.",
        disposition="retire in favour of the live owner, or wire and measure",
        changes="declare the owner of the canonical row")


def _principle(qid, cg):
    return dict(
        qid=qid, canonical=[cg], klass="supporting_primitive",
        alignment="partial", outcomes=[], missing=[],
        code="services/caption_principles.py; principle_quality_id()",
        behaviour="A teaching principle attachable to a caption.",
        fp="principle_cue is empty in production because every catalogue "
           "principle is shadow, so no principle can reach a caption.",
        disposition="keep; unblock by grading the principle catalogue",
        changes="principle promotion packet")


RESOLVED = [
    _concept("concept:coached_development", ["CG-07-11", "CG-10-09"],
             "Activating an undeveloped piece in the opening."),
    _concept("concept:concept_central_pawn_break", ["CG-12-11"],
             "A central structural break."),
    _concept("concept:concept_iqp", ["CG-12-01"],
             "Isolated queen pawn handling."),
    _concept("concept:concept_knight_outpost", ["CG-11-07"],
             "Occupying a stable advanced square."),
    _concept("concept:concept_luft", ["CG-08-35", "CG-11-16"],
             "Making an escape square for the king."),
    _concept("concept:concept_minority_attack", ["CG-12-14"],
             "Minority attack."),
    _concept("concept:concept_prophylactic_king_tuck", ["CG-11-16"],
             "Prophylactic king move."),
    _concept("concept:concept_rook_open_file", ["CG-11-08"],
             "Rook to an open file."),
    _concept("concept:concept_rook_seventh", ["CG-11-10"],
             "Rook to the seventh rank."),
    _concept("concept:endgame_active_rook", ["CG-14-14"], "Active rook."),
    _concept("concept:endgame_create_passed_pawn", ["CG-14-08", "CG-14-09"],
             "Creating a passed pawn."),
    _concept("concept:endgame_king_centralization", ["CG-14-36"],
             "King centralization."),
    _concept("concept:endgame_lucena", ["CG-14-12"], "Lucena position."),
    _concept("concept:endgame_opposition", ["CG-14-01"], "Opposition."),
    _concept("concept:endgame_philidor", ["CG-14-13"], "Philidor position."),
    _concept("concept:endgame_rule_of_square", ["CG-14-05"],
             "Rule of the square."),
    _concept("concept:endgame_stop_promotion", ["CG-14-21", "CG-12-07"],
             "Stopping a promotion."),
    _concept("concept:opening_castling", ["CG-10-13"], "Castling in time."),
    _concept("concept:opening_center", ["CG-10-15", "CG-07-12"],
             "Central control in the opening."),
    _concept("concept:opening_development_with_tempo",
             ["CG-10-09", "CG-07-11"], "Developing with tempo."),
    _concept("concept:opening_plan_play", ["CG-10-05"],
             "Playing the opening's typical plan."),
    _concept("concept:opening_play", ["CG-10-01", "CG-10-03"],
             "Repertoire play through known positions."),
    _concept("concept:opening_sound_deviation", ["CG-10-06"],
             "Handling a departure from theory."),
    _concept("concept:trap_detection", ["CG-10-07", "CG-10-08"],
             "Entering or exploiting an opening trap."),

    _curriculum("curriculum:endgame_exact_position"),
    _curriculum("curriculum:opening_exact_decision"),
    _curriculum("curriculum:opening_exact_position"),
    _curriculum("curriculum:opening_plan_exact_decision"),
    _curriculum("curriculum:opening_plan_exact_position"),
    _curriculum("curriculum:trap_exact_decision"),
    _curriculum("curriculum:trap_exact_position"),

    _brain("brain:hanging_piece_detector", "CG-20-01", "Hanging piece."),
    _brain("brain:king_safety_detector", "CG-07-13", "King safety."),
    _brain("brain:trapped_piece_detector", "CG-08-24", "Trapped piece."),

    _principle("principle:TAC_FORK_PATTERN", "CG-08-01"),
    _principle("principle:TAC_HANGING_PIECE", "CG-20-01"),
    _principle("principle:END_RULE_OF_SQUARE", "CG-14-05"),

    dict(qid="knowledge:development", canonical=["CG-07-11", "CG-10-09"],
         klass="partial_canonical", alignment="partial",
         outcomes=["recognition"], missing=["execution"],
         code="services/detector_quality.py (PLAN); "
              "move_observations.development_decision, 4.2% of moves",
         behaviour="Development decision per move. One of the few behavioural "
                   "signals at PLAN grade that has stored data.",
         fp="The 4.2% presence rate is unexplained - either development "
            "decisions are genuinely that rare, or the detector under-fires. "
            "Not measured either way.",
         disposition="keep; explain the 4.2%",
         changes="an opportunity denominator: how often was a development "
                 "decision available at all"),

    dict(qid="legacy_endgame:rule_of_square", canonical=["CG-14-05"],
         klass="duplicate", alignment="partial", outcomes=[], missing=[],
         code="services/detector_quality.py (DISABLED)",
         behaviour="Legacy rule-of-the-square implementation.",
         fp="Superseded by concept:endgame_rule_of_square.",
         disposition="retire; concept:endgame_rule_of_square owns CG-14-05",
         changes="none"),

    dict(qid="gap:opening_knowledge:left_book_for_a_worse_move",
         canonical=["CG-10-06"], klass="partial_canonical",
         alignment="partial", outcomes=["recognition"], missing=[],
         code="services/detector_quality.py (SHADOW)",
         behaviour="Left theory for an inferior move.",
         fp="0 of 2,013 lichess games carried an opening, so this detector "
            "was structurally blind on that half of the corpus.",
         disposition="keep; blocked by the opening backfill",
         changes="opening attribution for lichess imports"),

    dict(qid="gap:opening_knowledge:retreated_a_developed_piece",
         canonical=["CG-10-10"], klass="partial_canonical",
         alignment="partial", outcomes=["recognition"], missing=[],
         code="services/detector_quality.py (SHADOW)",
         behaviour="Moved an already-developed piece again in the opening.",
         fp="CG-10-10 excludes forced retreat, tempo gain and planned "
            "redeployment; not verified that any of the three is checked.",
         disposition="verify the three exclusions",
         changes="exclusion tests against the canonical clause"),
]
