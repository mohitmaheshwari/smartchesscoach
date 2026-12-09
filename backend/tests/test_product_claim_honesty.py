"""Regression guards for high-risk player-development claims.

These checks complement the behavioral PIC tests. They keep legacy surfaces
from reintroducing claims that their current data cannot support.
"""

from pathlib import Path
import sys


BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


def _source(relative_path: str) -> str:
    return (REPO_ROOT / relative_path).read_text(encoding="utf-8")


def test_focus_window_completion_does_not_claim_mastery_or_improvement():
    from coach_state.focus_lock_service import get_lock_copy

    headline, message = get_lock_copy("COMPLETED", "FORCING_BLIND")

    assert headline == "Focus checkpoint passed."
    assert "master" not in headline.lower()
    assert "improv" not in message.lower()


def test_win_streak_copy_does_not_claim_real_improvement():
    source = _source("backend/home_intelligence_service.py")

    assert "win streak shows real improvement" not in source


def test_legacy_progress_records_do_not_render_fixed_or_mastered_claims():
    source = _source("backend/routes/player.py")

    assert '"message": f"Fixed:' not in source
    assert '"message": f"Mastered via reflection' not in source


def test_reengagement_email_does_not_claim_improvement_from_profile_label():
    from scripts.generate_reengagement_emails import build_subject, trend_hook

    subject = build_subject("Asha", "improving", "Italian", 30)
    hook = trend_hook("improving", 10)

    assert "getting better" not in subject.lower()
    assert "getting better" not in hook.lower()
    assert "improv" not in hook.lower()


def test_landing_describes_comparison_instead_of_claiming_recovery_detection():
    source = _source("frontend/src/pages/Landing.jsx")

    assert "knows when you've improved" not in source


def test_pricing_does_not_offer_unverified_recurring_checkout():
    """Nobody may be charged for a recurring plan we do not run yet.

    This used to look for the sentence "Subscriptions temporarily
    unavailable". The page stopped saying that on 2026-11-28 -- it was an
    error message in the slot where the price goes, and Pricing.test.jsx now
    forbids it -- so the guard failed on wording while the claim it exists
    for was still kept. It now checks the claim: the pay button is drawn only
    when the server says checkout is open, the server cannot say so against
    live keys, and the page tells the visitor why.
    """
    source = " ".join(_source("frontend/src/pages/Pricing.jsx").split())

    # One pay button, and it lives inside the checkout-is-open branch.
    assert source.count('data-testid="subscribe-button"') == 1
    assert ") : config?.enabled ? ( <button onClick={handleSubscribe}" in source
    # The click itself refuses too.
    assert "if (!config?.enabled) {" in source
    # And the page says so, in words.
    assert "Not on sale yet. Nothing to pay today." in source
    assert "we are not taking money until" in source


def test_live_payment_keys_can_never_open_checkout(monkeypatch):
    from routes.billing import LEGACY_CHECKOUT_FLAG, _checkout_enabled

    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_live_example")
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", "example")
    monkeypatch.setenv(LEGACY_CHECKOUT_FLAG, "true")

    assert _checkout_enabled() is False
