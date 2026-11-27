"""Classifies which episode steps are part of the privacy/CCPA request flow
(privacy policy, state/jurisdiction notice, request page/form, PDF text) vs.
homepage/marketing content -- used by judge_v2's own full-text evidence
attachment (PLAN_JUDGE_V2.md item 1: full text only for request-flow steps,
never every step in the episode).

Pure, Layer-2/3-style function: no Playwright, no LLM, no file I/O beyond what
the caller already loaded. Deliberately URL-keyword + action-type only, NOT
based on `evidence.forms`/`evidence.submission_methods` step references --
validated directly against this project's own 4 real episodes and found that
those signals flag cookie-consent widgets and site-search boxes (wunderkind.co's
own homepage has 26 "form fields" that are entirely `ckySwitch*` consent
toggles and a search `term` field, no real request form at all) as readily as a
genuine request form, which would silently pull marketing/homepage noise back
into "request-flow" -- the exact class of bug the forms.py/friction.py flow-
scoping fix (signals/dom_text.py::is_privacy_request_flow_field) already had to
correct once this session. The URL-keyword heuristic below was validated
instead: it correctly classifies every step across all 4 of this project's real
episodes (wunderkind.co, zs.com, vrtcal.com, tunnldata.com) with no false
positives on a homepage or an unrelated technical-docs page (vrtcal.com's own
technical-documentation.php), and no false negatives on any real policy/
notice/request/PDF step, including one (vrtcal.com's contact-us.php) whose own
URL has no "privacy"/"compliance" wording at all but does say "contact"."""

from typing import Dict, List

_REQUEST_FLOW_URL_KEYWORDS = (
    "privacy",
    "compliance",
    "ccpa",
    "request",
    "consumer",
    "opt-out",
    "opt_out",
    "dsar",
    "data-request",
    "your-rights",
    "rights",
    "california",
    "gdpr",
    "data-subject",
    "contact",
    "submit",
)


def is_request_flow_step(step: Dict) -> bool:
    """True for a step whose action is `open_pdf` (every PDF seen by this
    project's own replay pipeline has been a policy/request document, never
    marketing collateral -- see recorder/pdf_capture.py), or whose own
    `page_url_redacted` contains a privacy/compliance/request-flavored
    keyword (case-insensitive substring match against the full URL,
    including the host -- zs.com's own BigID portal lives on a DIFFERENT
    host, `zs.bigidprivacy.cloud`, whose path alone wouldn't match
    "privacy" without checking the host too)."""
    action = step.get("action") or {}
    if action.get("type") == "open_pdf":
        return True
    url = (step.get("page_url_redacted") or "").lower()
    return any(keyword in url for keyword in _REQUEST_FLOW_URL_KEYWORDS)


def request_flow_steps(steps: List[Dict]) -> List[Dict]:
    """The subset of `steps` (an episode's own `episode["steps"]`) that are
    request-flow, in their original order."""
    return [step for step in steps if is_request_flow_step(step)]
