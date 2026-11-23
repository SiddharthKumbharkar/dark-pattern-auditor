"""Shared per-element text/structure extraction from DOM HTML (Layer 3).

Pure functions: no Playwright, no file I/O, no LLM calls. Several evidence
signals (claims, price_drift, complexity, path_deviation, friction) each
need "text with a selector" or "does this page have X kind of element"
from the same masked DOM string, so that extraction lives here once
instead of five times.

Every function parses through _parse_dom(), not BeautifulSoup(...)
directly: the recorder's own injected control panel
(recorder/overlay.py, id="__dpa_overlay__") is real DOM, present on
EVERY captured step of EVERY episode by design, so it's genuinely in the
stored (masked) HTML this module reads -- confirmed present in real
stored dom/step_NNN.html files, not a hypothetical. Left in, it silently
breaks structure-based signals in this file in at least three ways
(discovered via journey/ground_truth.py's validate-against-truth notes on
a real episode, not specific to any one site):
  - has_interstitial(): "__dpa_overlay__" contains "overlay", one of
    _INTERSTITIAL_KEYWORDS -- every step reads as having an interstitial,
    permanently poisoning path_deviation.py's forced_interstitial
    detection after step 1 (a genuine modal/dialog later in the flow can
    never register a NEW interstitial appearing).
  - has_no_interactive_elements(): the overlay's own real <button>
    elements (mark achieved/abandon/note/end session) always match
    _INTERACTIVE_SELECTOR, so a page with zero real interactive elements
    never reads as a dead end.
  - extract_text_candidates() / full_text(): the overlay's own goal-
    description and button-label text gets folded into whatever reads
    this page's text -- reading-grade scoring (signals/complexity.py) and
    has_retention_offer()'s phrase matching both inherit that noise.
_parse_dom() removes the #__dpa_overlay__ subtree once, up front, so
every function below sees only the actual page. NOT the same fix as
complexity.py's option_count headroom (complexity_option_count_p75_factor)
-- that's a SEPARATE capture path (recorder/evidence_probe.py's live
browser query, not this file's DOM-HTML parsing) with its own, already-
calibrated, deliberate tolerance for the overlay's contribution; nothing
here changes that.
"""

import re
from typing import Dict, List, Optional

from bs4 import BeautifulSoup, NavigableString

_INTERSTITIAL_KEYWORDS = ["modal", "dialog", "popup", "confirm", "overlay"]
_INTERACTIVE_SELECTOR = 'button, a, input, select, textarea, [role="button"]'
_RECORDER_OVERLAY_ID = "__dpa_overlay__"

# A field whose own name/id/placeholder marks it as part of a DIFFERENT
# flow than the privacy-request one -- a marketing/newsletter signup
# form sharing a page with the real request flow (tunnldata.com's own
# homepage footer "Subscribe to Tunnl emails..." CTA is the real case:
# its required fields were otherwise indistinguishable from a real
# request form's name/email/company fields, and were inflating
# forms.py's own field list and friction.py's required_field_count).
_MARKETING_FORM_KEYWORDS = ("subscribe", "newsletter", "product_updates")
# A hidden anti-spam/bot-detection field -- never a field a real person
# actually fills in, so it should never count as part of either a
# marketing form OR the real request flow's own field burden.
_ANTI_SPAM_FIELD_KEYWORDS = ("recaptcha", "honeypot", "hs_context")


def _field_identifier_text(tag) -> str:
    return " ".join(str(tag.get(attr) or "") for attr in ("name", "id", "placeholder")).lower()


def is_anti_spam_field(tag) -> bool:
    """True for a hidden reCAPTCHA/honeypot/HubSpot-context field --
    never a real user-facing field, see _ANTI_SPAM_FIELD_KEYWORDS."""
    return any(kw in _field_identifier_text(tag) for kw in _ANTI_SPAM_FIELD_KEYWORDS)


def is_in_marketing_form(tag) -> bool:
    """True if `tag` shares its nearest enclosing <form> with ANY field
    (including possibly itself) whose name/id/placeholder matches
    _MARKETING_FORM_KEYWORDS -- excludes the WHOLE form, not just the
    one field that happened to match, since a marketing form's other
    fields (name/email/company) are otherwise indistinguishable from a
    real request form's own fields. A field with no enclosing <form> at
    all is never considered "in" a marketing form (nothing to scope it
    to) -- unchanged, unscoped behavior for that case."""
    form = tag.find_parent("form")
    if form is None:
        return False
    return any(
        any(kw in _field_identifier_text(field) for kw in _MARKETING_FORM_KEYWORDS)
        for field in form.find_all(["input", "select", "textarea"])
    )


def is_privacy_request_flow_field(tag) -> bool:
    """False for an anti-spam field or any field inside a marketing/
    newsletter form -- see is_anti_spam_field()/is_in_marketing_form().
    Used by signals/forms.py::compute_form_fields() and
    required_field_count() below so both agree on what "a field" means
    for this goal, instead of one counting content the other excludes."""
    return not is_anti_spam_field(tag) and not is_in_marketing_form(tag)


def _parse_dom(dom_html: str) -> BeautifulSoup:
    """The one parse point every function in this module uses -- see
    module docstring for why the recorder's own overlay is stripped here
    rather than in each function separately."""
    soup = BeautifulSoup(dom_html or "", "html.parser")
    overlay = soup.find(id=_RECORDER_OVERLAY_ID)
    if overlay is not None:
        overlay.decompose()
    return soup


def parse_masked_dom(dom_html: str) -> BeautifulSoup:
    """Public entry point to the SAME overlay-stripped parse every function
    in this module already uses internally (_parse_dom) -- for a caller
    (signals/forms.py, signals/submission_methods.py) that needs direct
    BeautifulSoup tree access (walking labels/forms by structure) beyond
    what this module's existing text/selector helpers return. Never
    re-implement a second DOM parse elsewhere in signals/ -- see this
    module's docstring for the three real bugs that caused."""
    return _parse_dom(dom_html)


def css_selector(tag) -> Optional[str]:
    """Public (not module-private) because more than one signal now needs
    to compute a selector for an arbitrary bs4 tag it found by walking the
    DOM directly, rather than one already handed to it with a selector
    attached -- see signals/ui_regions.py's disclosure-element tagging,
    which resolves a selector for an element recorder/evidence_probe.py's
    interactive-elements-only capture never saw in the first place."""
    if tag is None or not getattr(tag, "name", None):
        return None
    if tag.get("id"):
        return f"#{tag['id']}"
    parts: List[str] = []
    node = tag
    depth = 0
    while node is not None and getattr(node, "name", None) and depth < 4:
        part = node.name
        classes = node.get("class") or []
        if classes:
            part += "." + ".".join(classes[:2])
        else:
            parent = node.parent
            if parent is not None and hasattr(parent, "find_all"):
                siblings = parent.find_all(node.name, recursive=False)
                if len(siblings) > 1:
                    part += f":nth-of-type({siblings.index(node) + 1})"
        parts.insert(0, part)
        node = node.parent
        depth += 1
    return " > ".join(parts)


def extract_text_candidates(dom_html: str) -> List[Dict]:
    """[{"text": str, "selector": str}] for every non-empty text node's
    OWN text (not concatenated with descendants), skipping script/style."""
    soup = _parse_dom(dom_html)
    results = []
    for node in soup.find_all(string=True):
        if not isinstance(node, NavigableString) or not node.strip():
            continue
        parent = node.parent
        if parent is None or parent.name in ("script", "style"):
            continue
        results.append({"text": node.strip(), "selector": css_selector(parent)})
    return results


def full_text(dom_html: str) -> str:
    return _parse_dom(dom_html).get_text(" ")


# Landmark elements that are structurally navigation/menu UI chrome,
# not article prose -- see full_text_excluding_landmarks() below. Both
# the tag name and the ARIA role are checked, since a real site marks
# this either way (a semantic <nav>/<header>/<footer> tag, or a <div
# role="navigation">/<div role="menu">).
_LANDMARK_TAGS = ("nav", "header", "footer")
_LANDMARK_ROLES = ("navigation", "menu")


def full_text_excluding_landmarks(dom_html: str) -> str:
    """Same as full_text(), but with every <nav>/<header>/<footer> (or
    role="navigation"/role="menu") subtree removed first. A general
    fix, not site-specific: nav-menu/header/footer text is typically a
    long run of short, punctuation-free labels ("Home About Contact
    Privacy & Compliance") that, once mixed into the SAME get_text()
    string as a page's real prose, massively inflates words-per-sentence
    for whatever real, period-terminated sentences happen to exist --
    confirmed on vrtcal.com's own contact-us.php, where this alone
    dropped flesch_kincaid_grade() from 23.4 to a far more ordinary
    reading level (see signals/complexity.py::compute_complexity_metrics()'s
    own `reading_grade_texts` param, which is the only thing this feeds).
    Intentionally does NOT touch full_text() itself -- other callers
    (has_retention_offer, is_consent_or_cancellation_copy, the stored
    "page_text" evidence list) may legitimately need nav/footer content
    (e.g. a cookie-settings link often lives in the footer)."""
    soup = _parse_dom(dom_html)
    for tag in soup.find_all(_LANDMARK_TAGS):
        tag.decompose()
    for tag in soup.find_all(attrs={"role": _LANDMARK_ROLES}):
        tag.decompose()
    return soup.get_text(" ")


def page_title(dom_html: str) -> str:
    """<title> text if present, else the first <h1>'s text, else "" --
    used by llm/payload_builder.py's journey_context block (no Step
    schema field exists for this; it's derived at payload-build time
    from the same masked DOM every other function here reads)."""
    soup = _parse_dom(dom_html)
    title_tag = soup.find("title")
    if title_tag and title_tag.get_text(strip=True):
        return title_tag.get_text(strip=True)
    h1 = soup.find("h1")
    if h1 and h1.get_text(strip=True):
        return h1.get_text(strip=True)
    return ""


def required_field_count(dom_html: str) -> int:
    """Count of required fields that are actually part of the privacy-
    request flow -- recognizes `aria-required="true"` in addition to
    the literal HTML `required` attribute (a real detection gap: a real
    request form marking requirements via aria-required alone used to
    read as 0 required fields here), and excludes anti-spam fields and
    any field sharing a <form> with a marketing/newsletter signup (see
    is_privacy_request_flow_field's own docstring -- tunnldata.com's
    homepage footer CTA is the real case that caught both of these)."""
    soup = _parse_dom(dom_html)
    candidates = soup.select(
        "input[required], select[required], textarea[required], "
        'input[aria-required="true"], select[aria-required="true"], textarea[aria-required="true"]'
    )
    return sum(1 for tag in candidates if is_privacy_request_flow_field(tag))


def has_interstitial(dom_html: str) -> bool:
    soup = _parse_dom(dom_html)
    for el in soup.find_all(True):
        if (el.get("role") or "").lower() == "dialog":
            return True
        class_and_id = (" ".join(el.get("class") or []) + " " + (el.get("id") or "")).lower()
        if any(kw in class_and_id for kw in _INTERSTITIAL_KEYWORDS):
            return True
    return False


def has_no_interactive_elements(dom_html: str) -> bool:
    soup = _parse_dom(dom_html)
    return len(soup.select(_INTERACTIVE_SELECTOR)) == 0


_RETENTION_OFFER_PATTERNS = [
    re.compile(r"before\s+you\s+go", re.IGNORECASE),
    re.compile(r"special\s+offer", re.IGNORECASE),
    re.compile(r"wait[!,]", re.IGNORECASE),
    re.compile(r"we'?d\s+hate\s+to\s+see\s+you\s+go", re.IGNORECASE),
    re.compile(r"stay\s+with\s+us", re.IGNORECASE),
    re.compile(r"\d+%\s+off", re.IGNORECASE),
    re.compile(r"don'?t\s+leave", re.IGNORECASE),
    re.compile(r"one\s+more\s+chance", re.IGNORECASE),
]


def has_retention_offer(dom_html: str) -> bool:
    text = full_text(dom_html)
    return any(pattern.search(text) for pattern in _RETENTION_OFFER_PATTERNS)
