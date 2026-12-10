"""Enumeration gate: every route's authorization posture, every run.

Reviews of this codebase were exploratory -- each one looked somewhere new and
found something new, so the score never converged and "did we get them all?"
had no answer. These tests replace that with a denominator: all 637 routes are
enumerated, and anything reachable without authentication must be declared.

A new unauthenticated route fails here the moment it is written, rather than
whenever someone next happens to read that file.
"""
from functools import lru_cache
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent
AUDIT = BACKEND / "scripts" / "audit_route_authorization.py"

sys.path.insert(0, str(BACKEND))


@lru_cache(maxsize=1)
def _audit():
    """One read of the real tree; it is sixty large files."""
    from scripts.audit_route_authorization import audit
    return audit()


def test_no_admin_path_route_is_missing_an_admin_gate():
    """An /admin/* route must be admin-gated, by dependency or in-body assert.

    Four were not: the feedback download had no auth at all, and
    send-all-weekly-summaries -- which mails EVERY user -- took only
    get_current_user behind a comment reading "use proper admin auth".
    """
    report = _audit()
    offenders = [
        f"{r['key']}  ({r['file']}:{r['line']}, deps={r['dependencies'] or 'NONE'})"
        for r in report["admin_path_not_admin_gated"]
    ]
    assert not offenders, (
        "admin-path routes reachable without an admin gate:\n  "
        + "\n  ".join(offenders)
    )


def test_every_public_route_is_declared():
    """Public routes are allowed, but only deliberately.

    The point is that a route cannot become publicly reachable silently --
    making one public requires an entry in PUBLIC_ROUTES with a reason, which
    shows up in the diff.
    """
    report = _audit()
    undeclared = [
        f"{r['key']}  ({r['file']}:{r['line']})"
        for r in report["undeclared_public"]
    ]
    assert not undeclared, (
        f"{len(undeclared)} route(s) are reachable without authentication and "
        "are not declared in PUBLIC_ROUTES. Either add an auth dependency or "
        "declare them with a reason:\n  " + "\n  ".join(sorted(undeclared))
    )


def test_the_audit_actually_enumerates_the_whole_surface():
    """Guard against the audit silently finding nothing and passing.

    A gate that reports zero because it parsed zero files is worse than no
    gate, because it reads as a pass.
    """
    report = _audit()
    assert report["total_routes"] > 500, (
        f"only {report['total_routes']} routes enumerated; the audit is "
        "probably not parsing the route modules"
    )
    assert report["authenticated"] > 400


def test_cors_is_never_wildcard_with_credentials():
    """A wildcard origin plus credentials defeats the allowlist entirely.

    Production echoed Access-Control-Allow-Origin: https://evil.example with
    Access-Control-Allow-Credentials: true, so any site could make credentialed
    requests to the API and read the responses.
    """
    source = (BACKEND / "server.py").read_text(encoding="utf-8")
    start = source.find("CORSMiddleware")
    assert start != -1, "CORS middleware registration not found"
    block = source[start:start + 700]
    if "allow_credentials=True" in block:
        assert 'allow_origins=["*"]' not in block, (
            "allow_origins=['*'] with allow_credentials=True lets any origin "
            "make credentialed requests"
        )
        assert "allow_origins=ALLOWED_ORIGINS" in block, (
            "credentialed CORS must use the explicit ALLOWED_ORIGINS allowlist"
        )


def test_audit_script_exits_nonzero_on_failure():
    """The gate must be usable from CI, not just from pytest."""
    result = subprocess.run(
        [sys.executable, str(AUDIT), "--json"],
        capture_output=True, text=True, cwd=str(BACKEND.parent),
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert '"total_routes"' in result.stdout


def test_no_two_routes_share_a_method_and_address():
    """Only the first one registered ever answers; the other is dead code."""
    twice = [f"{d['key']}  ({', '.join(d['at'])})" for d in _audit()["duplicate_routes"]]
    assert not twice, "two routes at one address:\n  " + "\n  ".join(twice)


def test_every_pinned_reviewer_route_still_exists():
    """A name left here after its route is gone would excuse the next one."""
    from scripts.audit_route_authorization import REVIEWER_DEPENDENCY, REVIEWER_ROUTES

    behind_the_gate = {
        r["key"] for r in _audit()["routes"] if REVIEWER_DEPENDENCY in r["dependencies"]
    }
    assert len(REVIEWER_ROUTES) == 15
    assert behind_the_gate == REVIEWER_ROUTES


def test_a_route_is_listed_at_the_address_server_py_mounts_it_on():
    keys = {r["key"] for r in _audit()["routes"]}
    assert "POST /api/analytics/events" in keys
    assert "POST /api/events" not in keys
    assert "GET /api/health" in keys


# ------------------------------------------------------ the gate still bites
#
# Everything above passes today, which by itself proves nothing. These add
# the fault to a copy of the real routes and check that it is caught.


@pytest.fixture
def copy(tmp_path, monkeypatch):
    import scripts.audit_route_authorization as module

    backend = tmp_path / "backend"
    (backend / "routes").mkdir(parents=True)
    for source in (BACKEND / "routes").glob("*.py"):
        shutil.copy(source, backend / "routes" / source.name)
    shutil.copy(BACKEND / "server.py", backend / "server.py")
    monkeypatch.setattr(module, "BACKEND", backend)

    def add(file, code):
        with open(backend / file, "a", encoding="utf-8") as handle:
            handle.write("\n\n" + code + "\n")
        return module.audit()

    return add


def test_a_new_open_route_fails(copy, monkeypatch):
    report = copy("routes/games.py", '@router.get("/everyones-games")\nasync def leak():\n    return []')
    assert [r["key"] for r in report["undeclared_public"]] == ["GET /api/games/everyones-games"]
    assert report["ok"] is False

    import scripts.audit_route_authorization as module

    monkeypatch.setattr(sys, "argv", ["audit"])
    assert module.main() == 1


def test_a_new_open_route_in_server_py_fails_too(copy):
    """The audit used to skip every route server.py hangs on its own router."""
    report = copy("server.py", '@api_router.get("/everything")\nasync def leak():\n    return []')
    assert [r["key"] for r in report["undeclared_public"]] == ["GET /api/everything"]


def test_a_new_route_in_a_file_nobody_mounted_yet_fails(copy):
    report = copy("routes/brand_new.py", '@router.post("/brand-new")\nasync def leak():\n    return []')
    assert [r["key"] for r in report["undeclared_public"]] == ["POST /api/brand-new"]


def test_a_sixteenth_admin_route_behind_the_reviewer_gate_fails(copy):
    report = copy(
        "routes/admin_lesson_evidence.py",
        '@router.get("/admin/lesson-evidence/everyone")\n'
        "async def more(user: User = Depends(require_geometry_reviewer)):\n    return []",
    )
    assert [r["key"] for r in report["admin_path_not_admin_gated"]] == [
        "GET /api/admin/lesson-evidence/everyone"
    ]
    assert report["undeclared_public"] == []
    assert report["ok"] is False


def test_a_new_admin_route_for_any_signed_in_user_fails(copy):
    report = copy(
        "routes/admin_detector_catalogue.py",
        '@router.get("/secrets")\n'
        "async def more(user: User = Depends(get_current_user)):\n    return []",
    )
    assert [r["key"] for r in report["admin_path_not_admin_gated"]] == [
        "GET /api/admin/detectors/secrets"
    ]


def test_a_second_route_at_the_same_address_fails(copy):
    report = copy(
        "routes/waitlist.py",
        '@router.get("/signup-status")\nasync def again():\n    return {}',
    )
    assert [d["key"] for d in report["duplicate_routes"]] == ["GET /api/signup-status"]
    assert report["undeclared_public"] == []
    assert report["ok"] is False


def test_renaming_the_placeholder_does_not_hide_a_second_route(copy):
    report = copy(
        "routes/academy.py",
        '@router.get("/report/{child}")\nasync def again(child: str):\n    return {}',
    )
    assert [d["key"] for d in report["duplicate_routes"]] == [
        "GET /api/academy/report/{token}"
    ]


def test_the_faults_left_in_place_are_printed_not_hidden(capsys, monkeypatch):
    from scripts.audit_route_authorization import main

    monkeypatch.setattr(sys, "argv", ["audit"])
    assert main() == 0
    printed = capsys.readouterr().out
    for fault in _audit()["known_faults"]:
        assert fault in printed
