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


def test_install_is_not_called_by_the_application():
    """The premise of the whole correction, asserted rather than remembered.

    If someone wires install() into the app, these grades become real and
    the board's `status` should then be read after install -- so this test
    failing is a signal to revisit the builder, not to delete the test.
    """
    backend = Path(__file__).resolve().parents[1]
    callers = []
    for path in list(backend.glob("*.py")) + list(
            (backend / "services").rglob("*.py")) + list(
            (backend / "routes").rglob("*.py")):
        text = path.read_text(encoding="utf-8", errors="ignore")
        if "detector_evidence" in text and "install()" in text:
            callers.append(path.name)
    assert callers == ["detector_evidence.py"], (
        "detector_evidence.install() now has an application caller (%s). The "
        "measurement-derived grades may be live; re-check whether the board's "
        "`status` should be read before or after install()." % callers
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


def test_the_install_gap_is_named_on_the_rows_it_affects(board):
    gapped = [r for r in board["detectors"] if r.get("install_gap")]
    assert gapped, "the seven shape mate rows should carry the gap"
    for row in gapped:
        assert row["status"] != row["status_if_measurements_installed"]
        assert "install()" in row["install_gap"]
        # It must not read as a detector defect: the measurement is on file.
        assert "nothing in the running app installs it" in row["install_gap"]


def test_a_row_is_never_marked_reaching_while_graded_shadow(board):
    """The direction of the error that would matter.

    Over-reporting delivery is what this whole file is about; a shadow row
    claiming to reach a player would be the same bug wearing new clothes.
    """
    for row in board["detectors"]:
        if row["status"] in ("SHADOW", "DISABLED", "WAIVED"):
            assert not row.get("reaches_player"), row["id"]
