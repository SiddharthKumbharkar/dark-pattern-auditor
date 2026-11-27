"""journey/request_flow_steps.py -- see PLAN_JUDGE_V2.md item 1.

tests/fixtures/request_flow_steps/*.json are {step_id, page_url_redacted,
action.type} only -- stripped down from this project's own 4 real episodes
(no DOM/screenshots/text, nothing beyond the already-redacted URL and action
type), committed so this test doesn't depend on local, gitignored storage/
episode data existing in whatever environment runs the suite."""

import json
import os

from journey.request_flow_steps import is_request_flow_step, request_flow_steps

FIXTURE_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "request_flow_steps")


def _step(url, action_type="open_page"):
    return {"page_url_redacted": url, "action": {"type": action_type}}


# -- unit-level, synthetic ---------------------------------------------------


def test_homepage_is_not_request_flow():
    assert is_request_flow_step(_step("https://example.com/")) is False


def test_privacy_policy_page_is_request_flow():
    assert is_request_flow_step(_step("https://example.com/privacy-policy")) is True


def test_pdf_is_always_request_flow_regardless_of_url():
    assert is_request_flow_step(_step("https://example.com/docs/foo.pdf", action_type="open_pdf")) is True


def test_unrelated_technical_docs_page_is_not_request_flow():
    assert is_request_flow_step(_step("https://example.com/technical-documentation.php")) is False


def test_keyword_match_checks_the_host_not_just_the_path():
    # Real case: zs.com's own BigID portal lives on a different host
    # (zs.bigidprivacy.cloud) whose PATH alone has no "privacy" in it.
    assert is_request_flow_step(_step("https://zs.bigidprivacy.cloud/consumer/#/abc123/1")) is True


def test_contact_us_page_is_request_flow():
    # Real case: vrtcal.com's own contact-us.php hosts the actual request
    # webform but has no "privacy"/"compliance"/"request" in its own URL.
    assert is_request_flow_step(_step("https://example.com/contact-us.php")) is True


def test_request_flow_steps_filters_and_preserves_order():
    steps = [
        _step("https://example.com/"),
        _step("https://example.com/privacy"),
        _step("https://example.com/about"),
        _step("https://example.com/docs/policy.pdf", action_type="open_pdf"),
    ]
    result = request_flow_steps(steps)
    assert [s["page_url_redacted"] for s in result] == ["https://example.com/privacy", "https://example.com/docs/policy.pdf"]


# -- real-episode-grounded regression ----------------------------------------
# Confirms the heuristic classifies every step correctly across this
# project's own 4 real episodes -- see request_flow_steps.py's own module
# docstring for why a forms/submission_methods-based fallback was
# considered and rejected (real false positives: cookie-consent widgets,
# site-search boxes).

_EXPECTED_CLASSIFICATION = {
    "wunderkind.co": {1: False, 2: True, 3: True},
    "zs.com": {1: False, 2: False, 3: True, 4: True, 5: True, 6: True},
    "vrtcal.com": {1: False, 2: False, 3: False, 4: True, 5: True, 6: True, 7: True, 8: True},
    "tunnldata.com": {1: False, 2: False, 3: True, 4: True, 5: True, 6: True},
}


def _load_fixture_steps(site):
    with open(os.path.join(FIXTURE_ROOT, f"{site}.json"), encoding="utf-8") as f:
        return json.load(f)


def test_real_episodes_classified_as_expected():
    for site, expected in _EXPECTED_CLASSIFICATION.items():
        steps = _load_fixture_steps(site)
        actual = {step["step_id"]: is_request_flow_step(step) for step in steps}
        assert actual == expected, f"{site}: expected {expected}, got {actual}"
