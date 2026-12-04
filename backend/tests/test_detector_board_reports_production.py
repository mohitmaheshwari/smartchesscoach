"""The board must report what production does, not what the builder does.

`scripts/build_detector_board.py` exists because a hand-written status went
stale. It then produced a worse failure: a status that was derived, and
derived from the wrong process.

The builder called `detector_evidence.install()` before reading any grade.
That function is called by the builder and by tests, and NOWHERE in the
running application -- `server.py` does not even import
`services.detector_evidence`. Importing it is not enough either: with the
import alone `shape:mate_in_one` is shadow, and only `install()` makes it
caption. So the board printed "12 CAPTION -- allowed to speak to a player"
for seven detectors that are shadow in production, inside the only process
that ever grants them that grade.

Measured 2026-12-04, after the fix: 523 rows, 222 registered, 301 waived,
5 caption, and **0 reaching a player**.

These tests pin the two things that made the old number wrong.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

BOARD = (Path(__file__).resolve().parents[1]
         / "data" / "detector_board.json")


@pytest.fixture(scope="module")
def board():
    if not BOARD.exists():
        pytest.skip("detector_board.json not built")
    return json.loads(BOARD.read_text(encoding="utf-8"))


def test_install_is_called_by_the_application():
    """The correction to the correction, and the reason the board is now right.

    This test used to assert the OPPOSITE -- that install() had no
    application caller -- because on 2026-12-04 it had none, and that was
    exactly the defect: the board read grades that existed only inside the
    build script. Its docstring then said "this test failing is a signal to
    revisit the builder, not to delete the test". It failed the same day, so
    the builder was revisited and this is the successor.

    Now `services/detector_catalogue.py` installs the evidence at import, so
    the grades are live in every process that can use the bus. If that call
    is removed, the board silently goes back to over-reporting delivery, and
    this is where that shows up.
    """
    backend = Path(__file__).resolve().parents[1]
    callers = []
    for path in list(backend.glob("*.py")) + list(
            (backend / "services").rglob("*.py")) + list(
            (backend / "routes").rglob("*.py")):
        text = path.read_text(encoding="utf-8", errors="ignore")
        if "detector_evidence" in text and "install()" in text:
            callers.append(path.name)
    assert "detector_catalogue.py" in callers, (
        "nothing in the application installs the measurements any more, so "
        "every measured grade is shadow in production while the board "
        "reports it as caption. Callers found: %s" % callers
    )


def test_the_board_agrees_with_itself_now_that_production_installs(board):
    """No row may claim a gap that the catalogue's install call has closed.

    The install gap was real and is now shut. A row still carrying one means
    production and the builder have drifted apart again.
    """
    gapped = [r["id"] for r in board["detectors"] if r.get("install_gap")]
    assert not gapped, (
        "%d row(s) still report an install gap (%s). Either the catalogue "
        "stopped installing the evidence, or the board is stale: run "
        "python scripts/build_detector_board.py"
        % (len(gapped), gapped[:5])
    )


def test_every_row_carries_the_delivery_fields(board):
    for row in board["detectors"]:
        assert "reaches_player" in row, row["id"]
        assert "status_if_measurements_installed" in row, row["id"]
        assert "install_gap" in row, row["id"]


def test_the_summary_leads_with_delivery_not_with_work(board):
    assert "reaches_a_player" in board
    assert board["reaches_a_player"] == sum(
        1 for d in board["detectors"] if d.get("reaches_player"))


def test_caption_grade_is_never_read_as_speaking(board):
    """Caption grade and zero delivery coexist today; the wording must allow it.

    All five caption rows are runtime-unvalidated, so `is_authorized` returns
    False for every one. The old status text said caption meant "allowed to
    speak to a player", which made this state unsayable.
    """
    meaning = board["status_meaning"]["CAPTION"]
    assert "reaches_player" in meaning
    assert "runtime_validated" in meaning
    for row in board["detectors"]:
        if row["status"] == "CAPTION" and not row.get("reaches_player"):
            break
    else:
        pytest.skip("no caption row is currently non-delivering")


def test_an_install_gap_is_well_formed_wherever_one_appears(board):
    """Kept as a guard, no longer as an expectation.

    This test used to assert a gap EXISTS ("the seven shape mate rows should
    carry the gap"). It did, for one day. `services/detector_catalogue.py`
    now installs the evidence at import, so the gap is shut and the
    assertion inverted -- see
    test_the_board_agrees_with_itself_now_that_production_installs.

    What survives is the shape: if the gap ever re-opens, it must be named
    in a way a reader can act on, and must not read as a detector defect
    when the measurement is on file.
    """
    for row in [r for r in board["detectors"] if r.get("install_gap")]:
        assert row["status"] != row["status_if_measurements_installed"]
        assert "install()" in row["install_gap"]
        assert "nothing in the running app installs it" in row["install_gap"]


def test_a_row_is_never_marked_reaching_while_graded_shadow(board):
    """The direction of the error that would matter.

    Over-reporting delivery is what this whole file is about; a shadow row
    claiming to reach a player would be the same bug wearing new clothes.
    """
    for row in board["detectors"]:
        if row["status"] in ("SHADOW", "DISABLED", "WAIVED"):
            assert not row.get("reaches_player"), row["id"]
