"""The catalogue is a schema, and this test enforces it.

WHY THIS EXISTS. Every detector failure this repository has had came from
the code and the catalogue disagreeing with nothing noticing:

  * detect_queen_fork was written on 2026-09-21, worked, and was called by
    nothing for ten weeks because nobody added it to a dict.
  * detect_opening_from_moves exists in three separate files.
  * The programme reported "351 detectors with no algorithm" and was wrong
    by at least 21, because the figure came from a hand mapping rather
    than from the tree.
  * back_rank_mate and missed_mate were rebuilt on 2026-11-30 by someone
    who did not know back_rank_mate_puzzle_proof.py and
    missed_mate_detector.py already existed.

Not one of those was a chess problem. They were bookkeeping nobody
enforced. So:

  EVERY catalogue row is either REGISTERED on the bus or WAIVED with a
  reason, and registered + waived must equal the catalogue exactly.

That makes the coverage number computed rather than asserted. Nobody can
write 351 in a report and be wrong by 21 again, because the number comes
from here.

THE RATCHET. COVERAGE_FLOOR may only ever go up. A change that leaves a
row neither registered nor waived fails; a change that silently waives a
row that used to work fails. Raising the floor is a deliberate edit with a
reason, the same way the schema pin in test_d_live_v1 works.
"""

import io
import json
import os
import re
import sys

import pytest

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)

from services import detector_bus                              # noqa: E402
import services.detector_catalogue                             # noqa: E402,F401
from services.detector_quality import (                        # noqa: E402
    QualityGrade, grade_for)
import services.detector_evidence as evidence                   # noqa: E402

CATALOGUE_CSV = os.path.join(BACKEND, "data", "detector_catalogue_v1.csv")
WAIVERS = os.path.join(BACKEND, "data", "detector_waivers.json")

# The ratchet. Raise it when coverage grows; it must never fall.
#
# 2026-12-01: 177 -> 193. The nineteen remaining Pawn-structure rows were
# built (CG-12-02 to CG-12-21), of which sixteen were newly registered and
# three took over from a detector that already existed. Measured on 13,058
# real decisions, those three incumbents fired 0, 0 and 1,548 times: two
# never answered their row at all, and the third answered a different
# question. Waivers fell 346 -> 330, and 330 + 193 = 523.
# 2026-12-01: 193 -> 203. Ten Tactical-motif rows, each measured twice --
# on 13,058 real decisions from 400 real games, and against the theme
# labels on 4,423,645 Lichess puzzles, which nobody here wrote. Two of
# the ten changed shape because of that second measurement: the x-ray
# row recalled 4.7% of 300 labelled xRayAttack puzzles against 3.50% of
# arbitrary decisions -- no discrimination at all -- and was rebuilt
# from the labelled positions to 71.0%, while the algorithm it replaced
# turned out to be CG-08-08 almost word for word and moved there.
# Waivers fell 330 -> 320, and 320 + 203 = 523.
# 2026-12-01: 203 -> 214. The eleven EPISODE rows. All eleven were
# defined in data/conditioned_rate_definitions.py with no slice_key and
# no metric_key, so the conditioned-rate registration loop skipped every
# one and nothing had ever run them. The catalogue called the blocker
# "needs an adapter registration", which understated it twice: an
# episode question is not a slice-against-baseline rate, and registering
# them at scope="game" would have been worse than waiving them, because
# the bus has no run_game_detectors. They are player scope, where a
# runner exists. Waivers 320 -> 309, and 309 + 214 = 523.
# 215 on 2026-12-01: CG-19-13's blocker read "needs episodes", which
# stopped being true the moment the extractor ran. The stale blocker is
# why the waiver reasons now come from the file that holds them rather
# than a bucket sentence.
COVERAGE_FLOOR = 221

VALID_NAMESPACES = {
    # Added 2026-12-02 with CG-15-06, CG-15-08 and CG-24-02, the first
    # rows whose evidence is the PLAYER'S ANSWER rather than the board.
    # It has to be its own namespace because the gate's grades mean
    # something different here: every other namespace answers "is this
    # read of the position true", and a probe row answers "can he do
    # this when asked", which may never be presented as what he does
    # unprompted. Sharing a namespace would let one authorisation cover
    # both claims.
    "probe",
    # Added 2026-12-02 with CG-13-17. Separate from "attention" because
    # that namespace's rows ACCUSE -- they claim what he missed -- and
    # this one CREDITS. Measurement showed the two claims need different
    # evidence bars on the very same witness (7.6x separation for the
    # accusation, 1.6x ungated for the credit), so one authorisation must
    # not be able to cover both directions.
    "defence",
    "gap", "shape", "principle", "concept", "brain", "curriculum",
    "knowledge", "legacy_endgame", "review", "tactic",
    "observation_concept", "endgame", "behaviour",
    # Added 2026-12-01 with the 25 CG-25 composite profiles. Deliberately
    # NOT folded into "behaviour": a composite is an ASSEMBLY of
    # behaviour measurements, not one of them, and its grade can never
    # exceed the weakest input it reads. Sharing the namespace would hide
    # exactly the distinction that cap depends on.
    "composite",
    # Added 2026-12-01 with the nineteen Pawn-structure rows. Separate
    # from "gap" because these are STRUCTURE reads -- what the pawns are
    # doing -- and separate from "concept" because the three incumbents
    # under that namespace were measured and two of them were silent on
    # all 13,058 decisions while the third answered a different question.
    "structure",
    # Added 2026-12-01 with the eight Tactical-motif rows the board can
    # prove alone. Separate from "shape" on purpose: every "shape" row is
    # served by shape_detectors.detect_x(board), a CENSUS of the
    # position, and each of these rows' own "must not fire" column
    # refuses a census -- "mere adjacency", "any collinear pieces", "two
    # aligned pieces that do not cooperate". A motif row claims what the
    # MOVE did, which is a different claim and so a different namespace.
    "motif",
    # Added 2026-12-01 with CG-08-09. Separate from "shape" because the
    # row moved OFF shape_detectors: measured on 400 puzzles Lichess
    # labels `skewer`, detect_skewer raised a shape on 7.5% and named
    # the played move on 0.0%, while verify_created_alignment proved
    # 64.8% and is attributed by construction. The namespace records
    # which of the two a row reads.
    "alignment",
    # Added 2026-12-01 with the eleven EPISODE rows. Separate from
    # "behaviour" because a behaviour row is a rate on a SLICE of his
    # moves against a baseline slice, and an episode row is a rate over
    # GAMES whose unit is an established state and its transitions. The
    # namespace records which of the two a row is.
    "episode",
    # Added 2026-12-02 with the first two Active Diagnostic rows,
    # CG-05-02 and CG-05-10. Separate from "motif" and "alignment"
    # because neither of those claims anything about what he MISSED: a
    # motif row says the move did something, and an attention row says a
    # concrete thing was there to be answered and his move did not answer
    # it. The denominator differs too -- an attention row is counted only
    # over decisions where a threat was named AND at least one legal move
    # answered it, never over all decisions, and the namespace is what
    # stops that denominator being quietly widened later.
    "attention",
}


def _catalogue_ids():
    with io.open(CATALOGUE_CSV, encoding="utf-8-sig") as fh:
        import csv
        return [r["detector_id"] for r in csv.DictReader(fh)]


def _waived():
    data = json.load(io.open(WAIVERS, encoding="utf-8"))
    return {w["id"]: w for w in data["waivers"]}


def test_the_catalogue_is_the_523_rows_it_claims_to_be():
    ids = _catalogue_ids()
    assert len(ids) == 523
    assert len(set(ids)) == 523, "duplicate detector_id in the catalogue"


def test_every_row_is_registered_or_waived_and_nothing_is_both():
    """The whole point. A row that is neither is a row nobody is tracking."""
    ids = set(_catalogue_ids())
    registered = set(detector_bus.registered_ids())
    waived = set(_waived())

    both = registered & waived
    assert not both, (
        "registered AND waived, so the waiver is stale: %s" % sorted(both)[:10])

    uncovered = ids - registered - waived
    assert not uncovered, (
        "%d rows are neither registered nor waived: %s"
        % (len(uncovered), sorted(uncovered)[:10]))

    assert len(registered) + len(waived) == len(ids)


def test_no_detector_claims_a_row_that_does_not_exist():
    """A registration naming CG-99-99 would never be noticed otherwise."""
    ids = set(_catalogue_ids())
    unknown = set(detector_bus.registered_ids()) - ids
    assert not unknown, "registered against unknown rows: %s" % sorted(unknown)

    waived_unknown = set(_waived()) - ids
    assert not waived_unknown, (
        "waivers for unknown rows: %s" % sorted(waived_unknown)[:10])


def test_coverage_only_ever_goes_up():
    n = len(detector_bus.registered_ids())
    assert n >= COVERAGE_FLOOR, (
        "coverage fell from %d to %d. A detector stopped being registered."
        % (COVERAGE_FLOOR, n))


def test_every_waiver_says_why():
    """A waiver without a reason is a row quietly dropped."""
    for did, w in _waived().items():
        assert w.get("reason"), "%s is waived with no reason" % did
        assert w.get("bucket"), "%s is waived with no bucket" % did


def test_every_quality_id_is_well_formed_and_in_a_known_namespace():
    """An id in an unknown namespace fails closed to shadow, so the
    detector runs and reaches nothing -- silently. That is how 22
    detectors were registered on 2026-11-30 under an invented `mate:`
    namespace and graded shadow without anyone being told."""
    bad = []
    for did, spec in detector_bus.registry().items():
        qid = spec.quality_id
        assert qid, "%s has no quality_id" % did
        if not re.fullmatch(r"[a-z_]+:[a-z0-9_:*]+", qid):
            bad.append((did, qid, "malformed"))
            continue
        ns = qid.split(":", 1)[0]
        if ns not in VALID_NAMESPACES:
            bad.append((did, qid, "unknown namespace %r" % ns))
    assert not bad, bad


def test_a_detector_reaching_a_player_has_a_recorded_measurement():
    """THE ONE THAT PROTECTS THE PLAYER. Nothing may be graded caption or
    plan by measurement without the measurement being on file, with its
    label set, sample size and negative control."""
    evidence.install()
    measured = {m.quality_id: m for m in evidence.MEASUREMENTS}
    for did, spec in detector_bus.registry().items():
        grade = grade_for(spec.quality_id)
        if grade in (QualityGrade.CAPTION, QualityGrade.PLAN):
            m = measured.get(spec.quality_id)
            if m is None:
                # an explicit, human-reviewed authorization is also fine
                continue
            assert m.recall is not None and m.n >= evidence.CAPTION_MIN_N
            assert m.has_negative_control(), (
                "%s is player-facing on recall alone: a rule that answers "
                "yes everywhere scores 100%% recall" % spec.quality_id)


def test_the_promotion_bar_rejects_recall_without_a_control():
    """The bar itself, tested directly, so loosening it is deliberate."""
    perfect_but_uncontrolled = evidence.Measurement(
        quality_id="shape:x", detector_id="CG-00-00",
        label_set="lichess:whatever", n=1000, recall=1.0)
    assert evidence.grade_from_measurement(
        perfect_but_uncontrolled) is QualityGrade.SHADOW

    controlled = evidence.Measurement(
        quality_id="shape:y", detector_id="CG-00-00",
        label_set="lichess:whatever", n=1000, recall=1.0,
        control_label_set="other", control_n=300, false_positive_rate=0.0)
    assert evidence.grade_from_measurement(controlled) is QualityGrade.CAPTION

    too_small = evidence.Measurement(
        quality_id="shape:z", detector_id="CG-00-00",
        label_set="lichess:whatever", n=10, recall=1.0,
        control_label_set="other", control_n=300, false_positive_rate=0.0)
    assert evidence.grade_from_measurement(too_small) is QualityGrade.SHADOW


def test_an_unknown_quality_id_still_fails_closed():
    assert grade_for("shape:there_is_no_such_detector") is QualityGrade.SHADOW


def test_a_measured_authorization_cannot_override_a_reviewed_one():
    """A human decision must always beat an automatic promotion, including
    a human DEMOTION of something the measurement likes."""
    from services.detector_quality import explicit_authorizations
    explicit = explicit_authorizations()
    if not explicit:
        pytest.skip("no explicit authorizations to check against")
    qid, auth = next(iter(explicit.items()))
    evidence.install()
    assert grade_for(qid) is auth.grade


def test_the_production_deriver_never_pays_for_an_engine():
    """A detector asking for multi-PV costs ~320ms a move. The nightly
    pipeline must not pay that by accident, so the production context is
    built with no engine and those detectors skip with a reason. If this
    ever changes, analysis time per game goes from seconds to minutes and
    nobody would see why."""
    import chess
    from services.detector_bus import MoveContext, EXPENSIVE_NEEDS

    ctx = MoveContext(board=chess.Board(), move=chess.Move.from_uci("e2e4"),
                      row={})
    for need in EXPENSIVE_NEEDS:
        assert not ctx.have(need), (
            "%s is available in a context with no engine or tablebase "
            "handle, so the production deriver would pay for it" % need)


def test_an_expensive_detector_is_skipped_not_silently_dropped():
    """Skipped and fired are different facts. A detector that could not
    run must say so, or a coverage report counts it as 'did not apply'."""
    import chess
    from services.detector_bus import MoveContext, run_move_detectors

    ctx = MoveContext(board=chess.Board(), move=chess.Move.from_uci("e2e4"),
                      row={})
    out = run_move_detectors(ctx)
    assert out["skipped"], "nothing reported as skipped without an engine"
    for did, why in out["skipped"].items():
        assert "needs unavailable" in why
    assert not out["errors"], out["errors"]


def test_a_registration_names_the_row_it_actually_claims():
    """THE GUARD THE ID CHECK CANNOT GIVE. A registration against a real
    but WRONG row passes every other test here: the id exists, it is not
    waived twice, the namespace is fine. Only the name catches it.

    Found on 2026-12-01: concept_rook_open_file was registered against
    CG-11-09, which is Semi-open-file control, when it belongs to
    CG-11-08, Open-file control. One digit, and the detector would have
    reported on a skill nobody was measuring.

    Matching is loose on purpose -- the registry carries a readable name,
    not a copy of the catalogue string -- but a registration whose name
    shares no significant word with its row is a mis-map.
    """
    import csv
    import re

    with io.open(CATALOGUE_CSV, encoding="utf-8-sig") as fh:
        names = {r["detector_id"]: r["detector"] for r in csv.DictReader(fh)}

    STOP = {"the", "a", "of", "and", "or", "in", "to", "for", "with", "on",
            "understanding", "recognition", "handling", "awareness",
            "management", "control", "usage", "use", "skill", "pattern",
            "preference", "tendency"}

    def words(text):
        return {w for w in re.findall(r"[a-z]+", (text or "").lower())
                if len(w) > 2 and w not in STOP}

    mismatched = []
    for did, spec in detector_bus.registry().items():
        want, got = words(names.get(did, "")), words(spec.name)
        if not want or not got:
            continue
        if not (want & got):
            mismatched.append((did, names.get(did), spec.name))
    assert not mismatched, (
        "registered name shares no word with the catalogue row, which "
        "usually means the wrong row: %s" % mismatched)


def test_the_published_board_matches_the_live_registry():
    """The board that reports our status must be regenerated, not typed.

    THIS TEST EXISTS BECAUSE OF A REAL FAILURE. The board at
    claude.ai/artifact/QC6ybMic8Ng4b5pgwbYDmN carried a hand-written
    status per row. On 2026-12-01 it still read "351 no algorithm yet"
    while 147 rows were registered and running: Mohit was reading a
    number that had been wrong for a day. The statuses are derived now,
    and this test fails if the committed data file has drifted from the
    registry that produced it, so the staleness cannot come back quietly.

    It compares the DERIVED fields only. The prose -- the catalogue's
    clauses and my reading of each row -- is carried across by the
    generator and is not recomputed, so it is not compared here.
    """
    import json
    import os
    import sys

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    board_path = os.path.join(root, "data", "detector_board.json")
    assert os.path.exists(board_path), (
        "data/detector_board.json is missing. Run "
        "python scripts/build_detector_board.py")

    sys.path.insert(0, os.path.join(root, "scripts"))
    import build_detector_board as gen

    with io.open(board_path, encoding="utf-8") as fh:
        committed = {d["id"]: d for d in json.load(fh)["detectors"]}

    fresh = {d["id"]: d for d in gen.build(root, "")["detectors"]}

    assert set(committed) == set(fresh), "the board is missing rows"

    DERIVED = ("status", "bucket", "scope", "quality_id", "needs",
               "algorithm", "evidence", "grade_source", "blocker")
    drifted = []
    for did in sorted(fresh):
        for key in DERIVED:
            if committed[did].get(key) != fresh[did].get(key):
                drifted.append((did, key, committed[did].get(key),
                                fresh[did].get(key)))
    assert not drifted, (
        "data/detector_board.json is stale against the live registry in "
        "%d place(s); run python scripts/build_detector_board.py and "
        "republish the board. First few: %s"
        % (len(drifted), drifted[:5]))


def test_the_test_coverage_ledger_covers_every_canonical_id():
    """Condition 10, enforced rather than asserted in a report.

    Mohit asked whether the behaviour table's 146 rows were the
    behavioural subset or the whole inventory. They were the subset. This
    test makes that question unanswerable-by-accident from now on: the
    ledger must carry every canonical id, and coverage is counted over
    (id, outcome) pairs because one tactical motif owes recognition,
    execution, prevention and retention separately.
    """
    import json
    import os
    import sys

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(root, "data", "detector_test_coverage.json")
    assert os.path.exists(path), (
        "data/detector_test_coverage.json is missing. Run "
        "python scripts/build_detector_test_coverage.py")

    with io.open(path, encoding="utf-8") as fh:
        cov = json.load(fh)

    with io.open(CATALOGUE_CSV, encoding="utf-8-sig") as fh:
        import csv
        ids = {r["detector_id"].strip() for r in csv.DictReader(fh)}

    got = {r["id"] for r in cov["rows"]}
    assert got == ids, (
        "the ledger and the catalogue disagree: %d missing, %d unknown"
        % (len(ids - got), len(got - ids)))
    assert cov["ids"] == len(ids) == 523

    # Every row lands in exactly one named state, and a state that means
    # "not tested" must carry its reason. A silent gap is the failure
    # this whole ledger exists to prevent.
    STATES = {"TESTED_SYNTHETIC", "SCENE_READY", "SCENE_BLIND",
              "NEEDS_SCENE",
              "NEEDS_DETECTOR", "CANNOT_SIMULATE", "OUT_OF_SCOPE",
              "RULE_TESTED"}
    for r in cov["rows"]:
        assert r["state"] in STATES, (r["id"], r["state"])
        if r["state"] in ("CANNOT_SIMULATE", "OUT_OF_SCOPE"):
            assert r["why"], "%s claims %s with no reason" % (r["id"],
                                                              r["state"])
        assert r["outcomes"], "%s owes no outcome" % r["id"]

    # And nothing may claim real-world validation from a synthetic run.
    for r in cov["rows"]:
        assert r["grade"] in ("not_tested", "synthetic_tested"), (
            "%s claims grade %r; a synthetic run cannot award more"
            % (r["id"], r["grade"]))


def test_every_authored_scene_names_a_registered_detector():
    """A scene for a detector that does not exist would run as a silent
    no-op and be counted as coverage."""
    from services.detector_scenes import SCENES

    reg = detector_bus.registry()
    orphans = sorted(set(SCENES) - set(reg))
    assert not orphans, (
        "scenes authored against unregistered detectors: %s" % orphans)


def test_no_composite_can_reach_a_player_on_its_own_authority():
    """A composite inherits its inputs' grades and can never exceed the
    weakest of them. None has a measurement, so every one must fail
    closed to shadow and be barred from every surface.

    This is checked at the gate rather than trusted to the composites'
    own code, because the gate is what production consults.
    """
    from services import detector_quality as dq
    from services.detector_composites import COMPOSITES

    for c in COMPOSITES:
        qid = "composite:%s" % c.detector_id.lower().replace("-", "_")
        grade = getattr(dq.grade_for(qid), "value", str(dq.grade_for(qid)))
        assert grade.lower() == "shadow", (
            "%s is graded %r with no measurement on record"
            % (c.detector_id, grade))
        for surface in ("plan", "caption"):
            assert not dq.can_influence(qid, surface), (
                "%s can influence the %s surface" % (c.detector_id,
                                                     surface))
