#!/usr/bin/env python3
"""Enumerate EVERY HTTP route and assert its authorization posture.

WHY THIS EXISTS

Reviews of this codebase have been exploratory: someone looks where their
attention goes and reports what they find. That can always surface something
new, so the score never converges and fixing findings never finishes the job.
An unauthenticated admin download route survived that way -- not because it was
hard to see, but because nobody had looked at that particular file yet.

This replaces judgement with enumeration. Every route decorator in the
codebase is matched to its handler, the handler's parameters are read for an
auth dependency, and anything reachable without authentication must appear in
PUBLIC_ROUTES below with a stated reason. A new unauthenticated route fails
the audit the moment it is added.

The point is the denominator. "We found some issues" becomes "N routes were
checked, M are public, all M are declared."

Usage:
    python backend/scripts/audit_route_authorization.py            # human
    python backend/scripts/audit_route_authorization.py --json     # machine
Exit code 1 if any undeclared public route exists, if an /admin address lets
in anyone but an admin, or if two routes share one method and address.
"""
from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path
import re
import sys

BACKEND = Path(__file__).resolve().parent.parent

# Dependencies that establish an authenticated caller.
AUTH_DEPENDENCIES = {
    "get_current_user",
    "require_admin",
    "require_super_admin",
    "require_geometry_reviewer",
}
# Dependencies that establish an ADMIN caller specifically.
# require_geometry_reviewer is deliberately NOT here. It also lets in named
# reviewers who are not admins, so it proves an /admin address is safe only
# for the routes listed one by one in REVIEWER_ROUTES below.
ADMIN_DEPENDENCIES = {"require_admin", "require_super_admin"}
REVIEWER_DEPENDENCY = "require_geometry_reviewer"
# Optional auth: caller may be anonymous, so the route is effectively public.
OPTIONAL_AUTH = {"get_current_user_optional"}

HTTP_METHODS = {"get", "post", "put", "patch", "delete", "head", "options"}

# Routes that are intentionally reachable without authentication.
# Every entry needs a reason. Adding one is a deliberate act, reviewable in
# the diff, which is the entire point -- a route cannot become public silently.
PUBLIC_ROUTES: dict[str, str] = {
    "GET /api/health": "liveness probe; no data",
    "GET /health": "liveness probe; no data",
    "POST /api/auth/login": "establishes a session",
    "POST /api/auth/register": "creates an account",
    "GET /api/auth/dev-login": "dev-mode only; gated by DEV_MODE",
    "GET /api/auth/google": "OAuth redirect",
    "GET /api/auth/google/callback": "OAuth callback",
    "POST /api/auth/logout": "clears a session",
    "GET /api/auth/me": "returns 401 when anonymous; the auth probe itself",

    # ---- Reference content and auth entry points, reviewed 2026-09-07 ----
    "GET /api/auth/google/login": "authentication entry point; establishes or completes a session",
    "GET /api/auth/status": "authentication entry point; establishes or completes a session",
    "GET /api/billing/config": "returns only plan price and whether payments are wired; no secrets",
    "GET /api/coach/modules/all": "static chess reference content; identical for every visitor",
    "GET /api/coach/principles-catalog": "static chess reference content; identical for every visitor",
    "GET /api/coach/theory/endgames": "static chess reference content; identical for every visitor",
    "GET /api/coach/theory/openings": "static chess reference content; identical for every visitor",
    "GET /api/coach/theory/rules": "static chess reference content; identical for every visitor",
    "GET /api/coach/theory/stats": "static chess reference content; identical for every visitor",
    "GET /api/coach/theory/tactical": "static chess reference content; identical for every visitor",
    "GET /api/community/puzzles": "aggregate community counts; no user identities",
    "GET /api/community/stats": "aggregate community counts; no user identities",
    "GET /api/endgames/categories": "endgame lesson reference content; identical for every visitor",
    "GET /api/endgames/lesson/{category_key}/{lesson_key}": "endgame lesson reference content; identical for every visitor",
    "GET /api/gamification/achievement-definitions": "static definitions (levels, XP, achievements); no user data",
    "GET /api/gamification/levels": "static definitions (levels, XP, achievements); no user data",
    "GET /api/gamification/xp-rewards": "static definitions (levels, XP, achievements); no user data",
    "GET /api/oauth/lichess/callback": "authentication entry point; establishes or completes a session",
    "GET /api/opening/resolve/{opening_name}": "opening library reference content; identical for every visitor",
    "GET /api/opening/variations/{base_opening}": "opening library reference content; identical for every visitor",
    "GET /api/openings/library": "opening library reference content; identical for every visitor",
    "GET /api/openings/match": "opening library reference content; identical for every visitor",
    "GET /api/principles/opening": "static chess reference content; identical for every visitor",
    "GET /api/public/openings": "public SEO content; deliberately crawlable",
    "GET /api/public/openings/{slug}": "public SEO content; deliberately crawlable",
    "GET /api/streak/focus-types": "static list of focus types; no user data",
    "GET /api/training/community-count": "aggregate community counts; no user identities",
    "GET /api/training/layer-info": "static taxonomy; no user data",
    "GET /api/training/lichess/opening": "proxied public Lichess opening data; no user data",
    "GET /api/training/lichess/search": "proxied public Lichess opening data; no user data",
    "GET /api/training/lichess/variations": "proxied public Lichess opening data; no user data",
    "GET /api/training/openings-database": "opening library reference content; identical for every visitor",
    "GET /api/training/tricks": "trap library reference content; identical for every visitor",
    "GET /api/training/tricks/categories": "trap library reference content; identical for every visitor",
    "GET /api/training/tricks/difficulty/{difficulty}": "trap library reference content; identical for every visitor",
    "GET /api/training/tricks/global-stats": "trap library reference content; identical for every visitor",
    "GET /api/training/tricks/opening/{opening_name}": "trap library reference content; identical for every visitor",
    "GET /api/training/tricks/{trap_key}": "trap library reference content; identical for every visitor",
    "GET /api/training/tricks/{trap_key}/practice": "trap library reference content; identical for every visitor",
    "GET /api/traps/checkmates": "trap library reference content; identical for every visitor",
    "GET /api/traps/difficulty/{difficulty}": "trap library reference content; identical for every visitor",
    "GET /api/traps/statistics": "trap library reference content; identical for every visitor",
    "GET /api/weakness-categories": "static taxonomy; no user data",
    "POST /api/auth/demo-login": "authentication entry point; establishes or completes a session",
    "POST /api/auth/google/mobile": "authentication entry point; establishes or completes a session",
    "POST /api/auth/session": "authentication entry point; establishes or completes a session",
    "POST /api/training/tricks/validate-avoidance": "trap library reference content; identical for every visitor",
    "POST /api/training/tricks/validate-recognition": "trap library reference content; identical for every visitor",
    "POST /api/traps/suggest": "trap library reference content; identical for every visitor",

    # ---- Academy pilot family links, 2026-11-05 (docs/academy_pilot_scope.md) ----
    # A parent has no account. Each child carries three long random tokens, and
    # a token opens only its own page; a wrong or short token is a 404.
    "GET /api/academy/consent/{token}": "family consent link; token opens only that child's consent page",
    "POST /api/academy/consent/{token}": "family consent link; records the parent's agreement",
    "POST /api/academy/consent/{token}/withdraw": "family consent link; the parent stops and deletes",
    "GET /api/academy/report/{token}": "family report link; shows only the coach-approved report",
    "GET /api/academy/homework/{token}": "family homework link; that child's homework position only",
    "POST /api/academy/homework/{token}/start": "family homework link; starts a try",
    "POST /api/academy/homework/{token}/move": "family homework link; one move of a try",
    "POST /api/academy/homework/{token}/stop": "family homework link; ends a try",
    "GET /api/academy/play/{token}": "class game link; that one game, from that child's side",
    "POST /api/academy/play/{token}/move": "class game link; a move, only on that side's turn",
    "POST /api/academy/play/{token}/resign": "class game link; that side resigns",
    # ---- First steps classes, 2026-11-06 (docs/first_steps_scope.md) ----
    # The class link works only after the parent's consent is given.
    "GET /api/academy/class/{token}": "family class link; that child's classes only, after consent",
    "POST /api/academy/class/{token}/start": "family class link; starts that child's next class",
    "POST /api/academy/class/{token}/answer": "family class link; one answer, judged on the server",
    "POST /api/academy/class/{token}/retry": "family class link; plays a game item again",
    "POST /api/academy/class/{token}/next": "family class link; moves to the next item",
    "POST /api/academy/class/{token}/practise": "family class link; repeats a lesson that child has finished",
    "POST /api/auth/forgot-password": "no session by definition; same answer for every email, mail limited per hour",
    "POST /api/auth/reset-password": "no session by definition; needs a one-time token from the email",

    # ---- Found by this audit and reviewed 2026-12-10 ----
    "GET /api/": "the API's name and the word running; no data",
    "GET /api/academy/class/{token}/reflect": "family class link; that child's reflection page only, after consent",
    "POST /api/academy/class/{token}/reflect/{key:path}": "family class link; one reflection answer, after consent",
    "DELETE /api/admin/view-as": "only ends the admin's own view-as, and only with its secret cookie",
    "GET /api/signup-status": "one yes or no: is sign-up open",
    "GET /api/rating-journeys": "anonymous rating curves and totals for the pricing page",
    "POST /api/waitlist": "the public invite form; one answer for every email, limited per address",
    "POST /api/analytics/events": "the landing page reports before anyone signs in; stores events only, limited per address",
}

# Admin addresses a named reviewer may also use. Pinned by name: the gate
# lets in people who are not admins, so a new /admin route that takes it must
# be a choice somebody makes here, not a copied line.
REVIEWER_ROUTES: frozenset[str] = frozenset({
    "GET /api/admin/geometry-gaps/next",
    "POST /api/admin/geometry-gaps",
    "GET /api/admin/geometry-gaps/results",
    "GET /api/admin/geometry-gaps/no-why/next",
    "POST /api/admin/geometry-gaps/no-why",
    "GET /api/admin/geometry-gaps/no-why/results",
    "GET /api/admin/geometry-gaps/unexplained/next",
    "POST /api/admin/geometry-gaps/unexplained",
    "GET /api/admin/geometry-gaps/unexplained/results",
    "GET /api/admin/geometry-gaps/claude-reasons/next",
    "POST /api/admin/geometry-gaps/claude-reasons",
    "GET /api/admin/geometry-gaps/claude-reasons/results",
    "GET /api/admin/lesson-evidence/next",
    "POST /api/admin/lesson-evidence",
    "GET /api/admin/lesson-evidence/results",
})

# Admin addresses that are right to have no admin gate.
ADMIN_PATH_EXEMPT: dict[str, str] = {
    "DELETE /api/admin/view-as":
        "while an admin views as a student the site sees only the student, so "
        "an admin gate here would leave the admin unable to get back",
}

# Known faults, left in place by decision. They do not fail the audit, and
# they are printed every time so that nobody reads them as fine. Delete the
# line when the fault is fixed: a line left behind would hide its return.
KNOWN_ADMIN_PATH_FAULTS: dict[str, str] = {
    "GET /api/admin/detectors":
        "any signed-in user can read the detector list; left alone for now, 2026-12-10",
}
KNOWN_DUPLICATES: dict[str, str] = {
    "GET /api/academy/me":
        "two handlers in routes/academy.py and only the first ever answers; "
        "the fix-child-login branch removes one",
}


def _decorator_route(node: ast.AST) -> tuple[str, str] | None:
    """Return (METHOD, path) if this decorator is a route registration.

    The owner may have any name. It was once limited to "router" and "app",
    which quietly skipped the two routes server.py hangs on `api_router`.
    """
    if not isinstance(node, ast.Call):
        return None
    func = node.func
    if not isinstance(func, ast.Attribute) or func.attr not in HTTP_METHODS:
        return None
    if not node.args:
        return None
    first = node.args[0]
    if not isinstance(first, ast.Constant) or not isinstance(first.value, str):
        return None
    return func.attr.upper(), first.value


def _depends_names(fn: ast.AST) -> set[str]:
    """Every name passed to Depends(...) anywhere in the signature."""
    found: set[str] = set()
    args = getattr(fn, "args", None)
    if args is None:
        return found
    defaults = list(args.defaults) + [d for d in args.kw_defaults if d is not None]
    for default in defaults:
        for sub in ast.walk(default):
            if (
                isinstance(sub, ast.Call)
                and getattr(sub.func, "id", None) == "Depends"
                and sub.args
            ):
                target = sub.args[0]
                name = getattr(target, "id", None) or getattr(target, "attr", None)
                if name:
                    found.add(name)
    # Annotated[...] style dependencies
    for arg in list(args.args) + list(args.kwonlyargs):
        if arg.annotation is not None:
            for sub in ast.walk(arg.annotation):
                if (
                    isinstance(sub, ast.Call)
                    and getattr(sub.func, "id", None) == "Depends"
                    and sub.args
                ):
                    target = sub.args[0]
                    name = getattr(target, "id", None) or getattr(target, "attr", None)
                    if name:
                        found.add(name)
    return found


# Some handlers take Depends(get_current_user) and then assert admin INSIDE the
# body. That is a real gate the signature cannot show, and treating it as a
# finding would fill the report with false positives -- which is how gates get
# muted and stop being run at all.
IN_BODY_ADMIN_ASSERTIONS = {
    "_ensure_authenticated_admin",
    "ensure_authenticated_admin",
    "_require_admin",
    "require_admin",
    "_assert_admin",
    "assert_admin",
}


def _asserts_admin_in_body(fn: ast.AST) -> str | None:
    """Name of an admin assertion called inside the handler body, if any."""
    for node in ast.walk(fn):
        if isinstance(node, ast.Call):
            name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            if name in IN_BODY_ADMIN_ASSERTIONS:
                return name
    return None


def _router_prefix(tree: ast.AST) -> str:
    """APIRouter(prefix="/x") if declared at module level."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "APIRouter":
            for kw in node.keywords:
                if kw.arg == "prefix" and isinstance(kw.value, ast.Constant):
                    return str(kw.value.value)
    return ""


def _mount_prefixes() -> dict[str, str]:
    """Where server.py mounts each routes/ module: {"auth": "/api", ...}.

    Read rather than assumed, because one is mounted deeper than "/api" and
    its route used to print at an address that does not exist.
    """
    server = BACKEND / "server.py"
    if not server.exists():
        return {}
    tree = ast.parse(server.read_text(encoding="utf-8", errors="replace"))
    module_of: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "routes":
            for alias in node.names:
                module_of[alias.asname or alias.name] = alias.name
    prefixes: dict[str, str] = {}
    for node in ast.walk(tree):
        if not (
            isinstance(node, ast.Call)
            and getattr(node.func, "attr", None) == "include_router"
            and node.args
            and isinstance(node.args[0], ast.Attribute)
        ):
            continue
        module = module_of.get(getattr(node.args[0].value, "id", ""))
        if module is None:
            continue
        prefixes[module] = ""
        for kw in node.keywords:
            if kw.arg == "prefix" and isinstance(kw.value, ast.Constant):
                prefixes[module] = str(kw.value.value)
    return prefixes


def _duplicates(routes: list[dict]) -> list[dict]:
    """Routes that share a method and address; only the first ever answers.

    {token} and {id} in the same place are the same address.
    """
    seen: dict[tuple[str, str], list[dict]] = {}
    for r in routes:
        seen.setdefault((r["method"], re.sub(r"\{[^}]*\}", "{}", r["path"])), []).append(r)
    return [
        {"key": group[0]["key"],
         "at": [f"{r['file']}:{r['line']} {r['handler']}" for r in group]}
        for group in seen.values() if len(group) > 1
    ]


def _admin_path_is_guarded(route: dict) -> bool:
    if route["admin_only"]:
        return True
    return (
        route["key"] in REVIEWER_ROUTES
        and REVIEWER_DEPENDENCY in route["dependencies"]
    )


def audit() -> dict:
    files = sorted(BACKEND.glob("routes/*.py")) + [BACKEND / "server.py"]
    mounts = _mount_prefixes()
    routes = []
    for path in files:
        if not path.exists():
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        prefix = _router_prefix(tree)
        if path.parent.name == "routes":
            prefix = mounts.get(path.stem, "/api") + prefix
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for dec in node.decorator_list:
                route = _decorator_route(dec)
                if not route:
                    continue
                method, raw_path = route
                deps = _depends_names(node)
                body_admin = _asserts_admin_in_body(node)
                authed = bool(deps & AUTH_DEPENDENCIES)
                admin = bool(deps & ADMIN_DEPENDENCIES) or bool(body_admin)
                optional = bool(deps & OPTIONAL_AUTH)
                full = f"{prefix}{raw_path}"
                routes.append({
                    "method": method,
                    "path": full,
                    "key": f"{method} {full}",
                    "file": path.relative_to(BACKEND.parent).as_posix(),
                    "line": node.lineno,
                    "handler": node.name,
                    "authenticated": authed,
                    "admin_only": admin,
                    "admin_via_body_check": body_admin,
                    "optional_auth": optional,
                    "dependencies": sorted(deps),
                })

    public = [r for r in routes if not r["authenticated"]]
    undeclared = [r for r in public if r["key"] not in PUBLIC_ROUTES]
    # An admin-PATH route that is not admin-gated is the sharpest failure.
    admin_path_unguarded = [
        r for r in routes
        if "/admin" in r["path"] and not _admin_path_is_guarded(r)
    ]
    admin_path_offenders = [
        r for r in admin_path_unguarded
        if r["key"] not in ADMIN_PATH_EXEMPT and r["key"] not in KNOWN_ADMIN_PATH_FAULTS
    ]
    all_duplicates = _duplicates(routes)
    duplicates = [d for d in all_duplicates if d["key"] not in KNOWN_DUPLICATES]
    known_faults = [
        f"{r['key']}: {KNOWN_ADMIN_PATH_FAULTS[r['key']]}"
        for r in admin_path_unguarded if r["key"] in KNOWN_ADMIN_PATH_FAULTS
    ] + [
        f"{d['key']}: {KNOWN_DUPLICATES[d['key']]}"
        for d in all_duplicates if d["key"] in KNOWN_DUPLICATES
    ]
    return {
        "ok": not undeclared and not admin_path_offenders and not duplicates,
        "duplicate_routes": duplicates,
        "known_faults": known_faults,
        "total_routes": len(routes),
        "authenticated": sum(1 for r in routes if r["authenticated"]),
        "admin_only": sum(1 for r in routes if r["admin_only"]),
        "public": len(public),
        "declared_public": len(public) - len(undeclared),
        "undeclared_public": undeclared,
        "admin_path_not_admin_gated": admin_path_offenders,
        "routes": routes,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--list-public", action="store_true")
    args = parser.parse_args()

    report = audit()
    if args.json:
        print(json.dumps(
            {k: v for k, v in report.items() if k != "routes"},
            indent=2, sort_keys=True, default=str,
        ))
        return 0 if report["ok"] else 1

    print(f"routes enumerated      : {report['total_routes']}")
    print(f"  authenticated        : {report['authenticated']}")
    print(f"  admin-gated          : {report['admin_only']}")
    print(f"  public               : {report['public']} "
          f"({report['declared_public']} declared, "
          f"{len(report['undeclared_public'])} UNDECLARED)")

    if args.list_public:
        print("\nall public routes:")
        for r in sorted(report["routes"], key=lambda x: x["key"]):
            if not r["authenticated"]:
                mark = " " if r["key"] in PUBLIC_ROUTES else "!"
                print(f"  {mark} {r['key']:58s} {r['file']}:{r['line']}")

    if report["admin_path_not_admin_gated"]:
        print(f"\nADMIN-PATH ROUTES WITHOUT AN ADMIN DEPENDENCY "
              f"({len(report['admin_path_not_admin_gated'])}):")
        for r in report["admin_path_not_admin_gated"]:
            print(f"  {r['key']:58s} {r['file']}:{r['line']}  deps={r['dependencies'] or 'NONE'}")

    if report["undeclared_public"]:
        print(f"\nUNDECLARED PUBLIC ROUTES ({len(report['undeclared_public'])}):")
        for r in sorted(report["undeclared_public"], key=lambda x: x["key"]):
            print(f"  {r['key']:58s} {r['file']}:{r['line']}")
        print("\nEach must either take an auth dependency or be added to "
              "PUBLIC_ROUTES with a reason.")

    if report["duplicate_routes"]:
        print(f"\nSAME METHOD AND ADDRESS TWICE ({len(report['duplicate_routes'])}):")
        for d in report["duplicate_routes"]:
            print(f"  {d['key']:58s} {', '.join(d['at'])}")

    if report["known_faults"]:
        print(f"\nKNOWN FAULTS, NOT FIXED ({len(report['known_faults'])}):")
        for line in report["known_faults"]:
            print(f"  {line}")

    print("\nRESULT:", "PASS" if report["ok"] else "FAIL")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
