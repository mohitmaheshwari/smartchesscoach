import sys

sys.path.insert(0, '/app/backend')

from services.verified_opening_traps import (
    get_verified_trap_by_name,
    select_preferred_trap,
    validate_verified_trap_registry,
)


def test_verified_trap_registry_is_legal():
    issues = validate_verified_trap_registry()
    assert issues == [], issues


def test_quarantined_siberian_trap_is_not_offered():
    # Quarantined 16 Dec 2026: the lesson's own 6...Qa5 loses (engine, best
    # 6...Nd5; tests/test_lesson_lines.py). The exact-line matcher itself is
    # still covered by the Elephant Trap test below.
    trap = select_preferred_trap(
        'sicilian_defense',
        ['e4', 'c5', 'Nf3', 'e6', 'd4', 'cxd4', 'Nxd4', 'Nf6', 'Nc3', 'Bb4']
    )

    assert trap is None


def test_siberian_trap_not_offered_for_other_sicilian_branch():
    trap = select_preferred_trap(
        'sicilian_defense',
        ['e4', 'c5', 'Nf3', 'd6', 'd4', 'cxd4', 'Nxd4', 'Nf6', 'Nc3', 'a6']
    )

    assert trap is None


def test_elephant_trap_still_available_for_qgd_line():
    trap = select_preferred_trap(
        'queens_gambit',
        ['d4', 'd5', 'c4', 'e6', 'Nc3', 'Nf6', 'Bg5', 'Nbd7', 'cxd5', 'exd5', 'Nxd5', 'Nxd5', 'Bxd8']
    )

    assert trap is not None
    assert trap.name == 'Elephant Trap'


def test_a_quarantined_trap_is_not_found_by_name():
    """A quarantined traps.json entry must not resolve by name.

    This used to use the Siberian Trap.  On 16 Dec 2026 that line was
    re-authored from the real Smith-Morra version and came back, so the guard
    now uses the Rubinstein Trap, which is still quarantined (the h7 tactic its
    text claims does not exist).
    """
    assert get_verified_trap_by_name('queens_gambit', 'Rubinstein Trap') is None


def test_the_restored_siberian_trap_is_found_by_name():
    trap = get_verified_trap_by_name('sicilian_defense', 'Siberian Trap')

    assert trap is not None
    assert trap.name == 'Siberian Trap'