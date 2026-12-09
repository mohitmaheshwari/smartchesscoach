"""Every model call this surface makes must say which surface made it.

Asked on 2026-12-09 what the Game Review coaching conversation costs per
reviewed game -- the number the decision to open the rollout turns on -- the
answer could not be measured. `llm_usage` held 131,575 rows and the price
table had a rate for the model, so the machinery was all there. But this
surface set no label, so its calls had landed in the shared `unattributed`
bucket, 104 rows over six weeks with `user_id: None` and `game_id: None`,
mixed in with every other caller in the API process. One row in that bucket
carried 1,458 output tokens, which no coaching act produces -- proof the
bucket is not this surface alone, and so proof that no per-game figure can
be read out of it.

The caption path has labelled its calls from the start, which is exactly why
its spend IS answerable ($8.04 over 47 days, 131,483 calls). This test holds
the conversation path to the same standard, at both endpoints that spend
money, so the question is answerable from production data next time instead
of being reasoned about from constants.
"""
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import llm_service  # noqa: E402


def _label_seen_by_a_call_made_here():
    """What `_record_usage` would stamp on a row written at this point."""
    return llm_service._USAGE_CONTEXT.get()


def test_usage_context_labels_a_call_made_inside_it():
    """The positive control: the mechanism works when it is used."""
    assert _label_seen_by_a_call_made_here() is None
    with llm_service.usage_context(surface="coaching_conversation",
                                   user_id="u1", game_id="g1"):
        label = _label_seen_by_a_call_made_here()
        assert label == {"surface": "coaching_conversation",
                         "user_id": "u1", "game_id": "g1"}
    assert _label_seen_by_a_call_made_here() is None, "the label must not leak"


@pytest.mark.parametrize("endpoint", ["conversation_open", "conversation_reply"])
def test_both_spending_endpoints_wrap_their_model_call(endpoint):
    """The two endpoints that call the model, and only those two.

    Read off the source rather than by running FastAPI: the import graph for
    these routes pulls in the whole app, and what matters is a property of
    the call site -- that the spend happens inside a labelled block.
    """
    source = (BACKEND / "routes" / "coaching_conversation.py").read_text(
        encoding="utf-8")
    start = source.index(f"async def {endpoint}(")
    body = source[start:source.index("\n@router", start) + 1
                  if "\n@router" in source[start:] else len(source)]
    assert "usage_context(" in body, (
        f"{endpoint} spends money on the model without labelling the spend; "
        "its rows will land in the shared 'unattributed' bucket and its cost "
        "per reviewed game will not be answerable")
    assert 'surface="coaching_conversation"' in body
    # Without these the row is attributable to the surface but not to a
    # student or a game, and "per reviewed game" stays unanswerable.
    assert "user_id=user.user_id" in body
    assert "game_id=body.game_id" in body


def test_the_label_is_set_before_the_call_not_after():
    """A block opened after the await would record nothing.

    Checked explicitly because the failure is invisible: the endpoint keeps
    working, the row is still written, and only the label is missing -- which
    is the exact shape of the defect this test exists to prevent recurring.
    """
    source = (BACKEND / "routes" / "coaching_conversation.py").read_text(
        encoding="utf-8")
    for call in ("open_conversation(", "continue_conversation("):
        # the `await <call>` that is a statement in an endpoint, not the import
        idx = source.index(f"await {call}")
        before = source[:idx]
        assert "usage_context(" in before, (
            f"no usage_context block is opened anywhere before {call}, so the "
            "model call it makes is unlabelled")
        opened = before.rindex("usage_context(")
        assert before.count("\n", opened, idx) <= 3, (
            f"the nearest usage_context block is {before.count(chr(10), opened, idx)} "
            f"lines before {call}, so it is not the block wrapping it; the spend "
            "would be recorded without a label")
