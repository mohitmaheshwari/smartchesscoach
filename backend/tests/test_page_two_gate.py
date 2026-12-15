"""The page-2 gate lets one account in and everybody else out."""
import os
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.page_two import page_two_on, page_two_on_for_email, page_two_emails


def who(email):
    return types.SimpleNamespace(email=email, user_id="u", role="user")


def test_the_one_account_is_in():
    assert page_two_on(who("bhutramohit@gmail.com")) is True


def test_case_and_spaces_do_not_matter():
    assert page_two_on(who("  BhutraMohit@Gmail.com ")) is True


def test_everybody_else_is_out():
    for email in ["someone@example.com", "shobhit.bhutra1993@gmail.com", "", None]:
        assert page_two_on(who(email)) is False, email


def test_an_account_with_no_email_is_out():
    assert page_two_on(types.SimpleNamespace(user_id="u")) is False


def test_the_env_var_replaces_the_default_rather_than_adding_to_it():
    os.environ["PAGE_TWO_EMAILS"] = "someone@example.com"
    try:
        assert page_two_on_for_email("someone@example.com") is True
        assert page_two_on_for_email("bhutramohit@gmail.com") is False
        assert page_two_emails() == {"someone@example.com"}
    finally:
        del os.environ["PAGE_TWO_EMAILS"]


def test_the_default_lets_in_mohit_and_the_test_login():
    saved = os.environ.pop("PAGE_TWO_EMAILS", None)
    try:
        assert page_two_on_for_email("bhutramohit@gmail.com") is True
        assert page_two_on_for_email("Coach-Test@ChessGuru.ai") is True
        assert page_two_on(who("coach-test@chessguru.ai")) is True
        assert page_two_on_for_email("someone@example.com") is False
    finally:
        if saved is not None:
            os.environ["PAGE_TWO_EMAILS"] = saved


if __name__ == "__main__":
    import traceback
    failed = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("ok  ", name)
            except Exception:
                failed += 1
                print("FAIL", name)
                traceback.print_exc()
    raise SystemExit(1 if failed else 0)


def test_the_phone_review_is_behind_the_same_gate():
    from routes.page_two import PAGE_TWO_SURFACES

    assert "review_2" in PAGE_TWO_SURFACES
