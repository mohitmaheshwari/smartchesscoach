"""The governing product philosophy must not live on a feature branch.

On 2026-12-08 `CHESSGURU_CONSTITUTION.md` existed only on
`coaching-conversation-pilot`. The document that takes precedence over every
engineering rule in `claude.md` was not on the default branch, so a session that
started from `working-code` could not read it and would never know it existed.

These tests are the mechanical part of "bring it into the normal development
workflow": the file is present, it is reachable from the engineering doc every
session loads, and the principles that are actually load-bearing are still in it.
They are deliberately cheap and have no imports from the application.
"""

from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CONSTITUTION = REPO / "CHESSGURU_CONSTITUTION.md"
# Windows is case-insensitive, Linux is not, and the repo has carried both
# spellings. Resolve whichever one this checkout actually has.
ENGINEERING_DOC = next(
    (p for p in (REPO / "CLAUDE.md", REPO / "claude.md") if p.exists()), None)


def test_the_constitution_is_on_this_branch():
    assert CONSTITUTION.exists(), (
        "CHESSGURU_CONSTITUTION.md is missing. It is the product direction and "
        "takes precedence over claude.md; it may not live only on a feature "
        "branch. Restore it before committing.")


def test_the_engineering_doc_points_at_the_constitution():
    assert ENGINEERING_DOC is not None, "no CLAUDE.md / claude.md in the repo root"
    text = ENGINEERING_DOC.read_text(encoding="utf-8", errors="replace")
    assert "CHESSGURU_CONSTITUTION.md" in text, (
        f"{ENGINEERING_DOC.name} does not reference CHESSGURU_CONSTITUTION.md. "
        "Every session loads the engineering doc; if the constitution is not "
        "linked from it, nobody reads it.")
    head = text[:2000]
    assert "CHESSGURU_CONSTITUTION.md" in head, (
        "the constitution reference must be near the top of the engineering doc, "
        "not buried after 27,000 characters of reference material.")


def test_the_load_bearing_principles_are_still_there():
    """Not a word count -- the specific clauses other code and docs rely on.

    If a principle is deliberately changed, change the assertion with it in the
    same commit. The point is that it cannot be dropped silently.
    """
    import re
    # Markdown wraps at 80 columns and emphasis markers land mid-phrase, so
    # match against whitespace- and asterisk-normalised text rather than the
    # raw file. "*measured\nto be wrong*" is the same clause as "measured to be
    # wrong" and a reflow must not fail this test.
    raw = CONSTITUTION.read_text(encoding="utf-8", errors="replace")
    text = re.sub(r"\s+", " ", raw.replace("*", "").replace("`", ""))
    required = {
        "the product is the coaching relationship":
            "principle 0 -- what ChessGuru is",
        "Unknown is a legitimate finding":
            "principle 7 -- not every dimension must produce a conclusion",
        "measured to be wrong":
            "principle 5's clause barring an impression built on a known-bad primitive",
        "523":
            "the standing commitment that no canonical concept is removed from scope",
    }
    missing = [why for phrase, why in required.items()
               if phrase.lower() not in text.lower()]
    assert not missing, "the constitution has lost: " + "; ".join(missing)
