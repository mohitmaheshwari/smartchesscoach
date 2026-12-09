"""The analysis writes model sentences only while the review page shows them.

2026-11-13 the page stopped showing them (33 of 87 were wrong). The analysis
went on writing about eighteen a game, before the review was ready, until
2026-12-10: 721 stored over 40 games, 0 on a card. Nothing said so, because
each half was right on its own. These tests hold the two halves together.
"""
import ast
import asyncio
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from services import llm_caption  # noqa: E402

FACTS = {"what_the_better_move_achieves": ["Nf3 develops a piece"],
         "the_move_played": "a3", "the_better_move": "Nf3"}


@pytest.fixture
def calls(monkeypatch):
    """Every model call made, with the writer switched on as production has it."""
    import llm_service
    made = []

    async def fake(*args, **kwargs):
        made.append(1)
        return "Nf3 was better here: Nf3 develops a piece."

    monkeypatch.setattr(llm_service, "call_llm", fake)
    monkeypatch.setattr(llm_caption, "LLM_CAPTIONS_ENABLED", True)
    monkeypatch.delenv("REVIEW_STORED_MODEL_CAPTIONS", raising=False)
    return made


def test_no_model_is_called_while_the_page_hides_the_sentence(calls):
    assert not llm_caption.captions_wanted()
    out = asyncio.run(llm_caption.write_caption(FACTS))
    assert calls == []
    assert out["caption"] is None


def test_turning_the_page_back_on_turns_the_writing_back_on(calls, monkeypatch):
    monkeypatch.setenv("REVIEW_STORED_MODEL_CAPTIONS", "1")
    assert llm_caption.captions_wanted()
    asyncio.run(llm_caption.write_caption(FACTS))
    assert calls == [1]


def test_the_writer_has_its_own_switch_too(calls, monkeypatch):
    monkeypatch.setenv("REVIEW_STORED_MODEL_CAPTIONS", "1")
    monkeypatch.setattr(llm_caption, "LLM_CAPTIONS_ENABLED", False)
    assert not llm_caption.captions_wanted()


def test_the_page_asks_the_same_switch():
    body = (BACKEND / "services" / "framework.py").read_text(encoding="utf-8")
    assert "stored_captions_shown()" in body
    assert "REVIEW_STORED_MODEL_CAPTIONS\"" not in body


def _process_job():
    tree = ast.parse((BACKEND / "analysis_worker.py").read_text(encoding="utf-8"))
    return next(n for n in tree.body
                if isinstance(n, ast.FunctionDef) and n.name == "_process_job")


def _is_gate(node):
    return (isinstance(node, ast.If) and isinstance(node.test, ast.Call)
            and getattr(node.test.func, "id", None) == "captions_wanted")


def _names(node):
    return {n.name for i in ast.walk(node) if isinstance(i, ast.ImportFrom)
            for n in i.names} | {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


def test_every_part_of_the_step_sits_behind_the_switch():
    """Building the facts costs time as well, so the step is skipped whole."""
    job = _process_job()
    gates = [n for n in ast.walk(job) if _is_gate(n)]
    assert len(gates) == 1
    step = {"write_caption", "build_facts", "_write_all", "_plans", "_flagged"}
    inside = {id(n) for s in gates[0].body for n in ast.walk(s)}
    outside = [n for n in ast.walk(job) if id(n) not in inside]
    used = {n.id for n in outside if isinstance(n, ast.Name)}
    used |= {a.name for n in outside if isinstance(n, ast.ImportFrom) for a in n.names}
    assert step & _names(gates[0]), "the step is gone; delete this test with it"
    assert not step & used


def test_nothing_else_in_the_product_writes_them():
    callers = [p.relative_to(BACKEND).as_posix() for p in BACKEND.rglob("*.py")
               if not {"tests", ".venv", "scripts"} & set(p.relative_to(BACKEND).parts)
               and "write_caption(" in p.read_text(encoding="utf-8", errors="ignore")]
    assert sorted(callers) == ["analysis_worker.py", "services/llm_caption.py"]
