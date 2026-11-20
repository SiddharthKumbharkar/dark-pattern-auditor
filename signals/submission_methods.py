"""Submission-method detection from a masked DOM snapshot (Layer 3). Pure
measurement -- no Playwright, no file I/O, no LLM, no subjective
judgement. Added for the PETs-comparison pilot (see
PLAN_PETS_COMPARISON.md): maps almost directly onto the vendored
DarkPatternRunResult.observed_submission_methods / meets_two_method_
requirement, and feeds Creating Barriers (a single method only),
Adding Steps (per-identifier/per-database resubmission framing), and
Privacy Mazes (methods fragmented across pages).

webform/account detection reads DOM STRUCTURE directly (a <form> with at
least one real field via signals/forms.py's is_data_entry_field(); the
account signal is passed in already-computed, from the SAME
compute_form_fields() call the caller already made for this step, so
account-requirement phrase/password-field logic is never duplicated --
see journey/evidence_extractor.py's wiring).

email/phone/mail (physical address) detection is necessarily placeholder-
token-based, not raw-value-based: by the time this module ever sees a
DOM snapshot, recorder/masking/dom_masker.py has already replaced any
real email/phone/address text with a stable placeholder token
([EMAIL]/[PHONE]/[ADDRESS], see recorder/masking/placeholders.py) --
masking runs BEFORE evidence extraction, by design (CLAUDE.md: raw values
never reach storage). This means a GENUINE limitation, disclosed here
rather than silently assumed away: this module can detect how many
distinct email/phone/address MENTIONS exist and where, but can never
compare their actual VALUES across pages (e.g. "page A and page B list
two different phone numbers" -- a real Conflicting-Information example in
the PETs taxonomy -- is NOT detectable this way, since both numbers are
masked to the same opaque token). mailto:/tel: href SCHEMES are read
directly -- this module only ever checks the scheme PREFIX
(`href.startswith("mailto:")`), never the address/number after it, so it
reads correctly whether that remainder is a real address or
dom_masker.py's own `_mask_href_links()` placeholder (recorder/masking/
dom_masker.py now masks the href value itself too, closing a real,
separate gap found while building this module -- see that function's own
docstring); either way, the real address/number is never read or
re-exposed here.

The three placeholder-token constants below are DUPLICATED from
recorder/masking/placeholders.py's PLACEHOLDER_EMAIL/PLACEHOLDER_PHONE/
PLACEHOLDER_ADDRESS, not imported -- signals/ has no existing precedent
for depending on recorder/ (the dependency direction runs the other way
today: recorder/masking/patterns.py imports FROM signals/price.py and
signals/urgency.py). Keep these three literal strings in sync by hand if
either module's placeholder text ever changes.
"""

from typing import Dict, List, Optional

from bs4 import NavigableString

from signals.dom_text import css_selector, parse_masked_dom
from signals.forms import is_data_entry_field

_PLACEHOLDER_EMAIL = "[EMAIL]"
_PLACEHOLDER_PHONE = "[PHONE]"
_PLACEHOLDER_ADDRESS = "[ADDRESS]"


def _form_entries(soup) -> List[Dict]:
    entries = []
    for form in soup.find_all("form"):
        field_count = sum(1 for tag in form.find_all(["input", "select", "textarea"]) if is_data_entry_field(tag))
        if field_count == 0:
            continue
        entries.append({
            "method_type": "webform",
            "selector": css_selector(form) or "",
            "detail": f"form with {field_count} field(s)",
        })
    return entries


def _link_entries(soup, scheme: str, method_type: str) -> List[Dict]:
    entries = []
    for a in soup.find_all("a", href=True):
        if a["href"].lower().startswith(scheme):
            entries.append({
                "method_type": method_type,
                "selector": css_selector(a) or "",
                "detail": f"{scheme} link",
            })
    return entries


def _placeholder_text_entries(soup, placeholder: str, method_type: str) -> List[Dict]:
    """One entry per DISTINCT text node containing `placeholder` -- not
    one aggregate entry per step -- so a page mentioning an email/phone/
    address in more than one place is visible as more than one data
    point (useful for Privacy Mazes' "methods fragmented across pages"
    framing even though the VALUES themselves can't be compared, see
    module docstring)."""
    entries = []
    for node in soup.find_all(string=True):
        if not isinstance(node, NavigableString) or placeholder not in node:
            continue
        parent = node.parent
        if parent is None or parent.name in ("script", "style"):
            continue
        entries.append({
            "method_type": method_type,
            "selector": css_selector(parent) or "",
            "detail": f"{placeholder} mentioned in page text (masked)",
        })
    return entries


def detect_submission_methods(step_id: int, dom_html: str, account_required: bool) -> List[Dict]:
    """account_required: the SAME value signals/forms.py::compute_form_fields()
    already computed for this step -- passed in, never re-derived, so this
    module has exactly one source of truth for "is an account required"
    (see module docstring)."""
    soup = parse_masked_dom(dom_html)

    entries: List[Dict] = []
    entries.extend(_form_entries(soup))
    entries.extend(_link_entries(soup, "mailto:", "email"))
    entries.extend(_link_entries(soup, "tel:", "phone"))
    entries.extend(_placeholder_text_entries(soup, _PLACEHOLDER_EMAIL, "email"))
    entries.extend(_placeholder_text_entries(soup, _PLACEHOLDER_PHONE, "phone"))
    entries.extend(_placeholder_text_entries(soup, _PLACEHOLDER_ADDRESS, "mail"))
    if account_required:
        entries.append({"method_type": "account", "selector": "", "detail": "account/login required"})

    for entry in entries:
        entry["step_id"] = step_id
    return entries
