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
never reach storage).

**Was a disclosed limitation, now closed for email/phone (see
PLAN_PETS_COMPARISON.md's fix-2 writeup):** previously, every email/phone
mention masked to the SAME bare "[EMAIL]"/"[PHONE]" token, so this module
could detect how many distinct mentions existed and where, but never
compare their actual VALUES across pages (e.g. "page A and page B list
two different phone numbers" -- a real Conflicting-Information example in
the PETs taxonomy -- was NOT detectable, since both numbers masked to the
identical opaque token). recorder/masking/dom_masker.py now tags a non-
form-input email/phone mention with a SALTED-HASH tag instead (e.g.
"[PHONE#3fa1]") -- same real value, same tag, within one episode; a
different value, a different tag -- without the real value ever being
stored. Every entry below carries that tag as `value_tag` when one is
present (not for `webform`/`account` entries, which never had one, and
not for a legacy-v1-recorded episode, which has no per-episode salt --
see dom_masker.py's own docstring); find_conflicting_submission_values()
below is the actual same-type-different-value check this module's own
limitation note used to say was impossible. mailto:/tel: href SCHEMES
are read directly -- this module only ever checks the scheme PREFIX
(`href.startswith("mailto:")`), never the address/number after it, so it
reads correctly whether that remainder is a real address or
dom_masker.py's own `_mask_href_links()` placeholder; either way, the
real address/number is never read or re-exposed here, only its tag.

The placeholder-token constants/patterns below are DUPLICATED from
recorder/masking/placeholders.py's PLACEHOLDER_EMAIL/PLACEHOLDER_PHONE/
PLACEHOLDER_ADDRESS/SALTED_PLACEHOLDER_PATTERN, not imported -- signals/
has no existing precedent for depending on recorder/ (the dependency
direction runs the other way today: recorder/masking/patterns.py imports
FROM signals/price.py and signals/urgency.py). Keep these in sync by hand
if either module's placeholder text ever changes.
"""

import re
from typing import Dict, List, Optional

from bs4 import NavigableString

from signals.dom_text import css_selector, parse_masked_dom
from signals.forms import is_data_entry_field

_PLACEHOLDER_ADDRESS = "[ADDRESS]"

# Matches both the bare tag (no salt was used -- a legacy v1-recorded
# episode) and the salted-hash tag (group 1 = the hex digest, used as
# `value_tag` below) -- see dom_masker.py's own docstring on when each
# form is produced.
_EMAIL_TAG_RE = re.compile(r"\[EMAIL(?:#([0-9a-f]+))?\]")
_PHONE_TAG_RE = re.compile(r"\[PHONE(?:#([0-9a-f]+))?\]")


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


def _link_entries(soup, scheme: str, method_type: str, tag_pattern: Optional[re.Pattern] = None) -> List[Dict]:
    """tag_pattern: the _EMAIL_TAG_RE/_PHONE_TAG_RE matching THIS method's
    own scheme's masked tag -- searched against the href value itself
    (mailto:/tel: is never masked at the scheme level, only the address/
    number after it, see dom_masker.py's _mask_href_links) so a real,
    salted value_tag can be attached here too, not just for a text-node
    mention of the same value."""
    entries = []
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if href.lower().startswith(scheme):
            entry = {
                "method_type": method_type,
                "selector": css_selector(a) or "",
                "detail": f"{scheme} link",
            }
            if tag_pattern is not None:
                match = tag_pattern.search(href)
                if match and match.group(1):
                    entry["value_tag"] = match.group(1)
            entries.append(entry)
    return entries


def _placeholder_text_entries(soup, pattern, method_type: str) -> List[Dict]:
    """One entry per DISTINCT masked-tag occurrence in a text node (not
    one aggregate entry per step) -- so a page mentioning an email/phone/
    address in more than one place is visible as more than one data
    point (useful for Privacy Mazes' "methods fragmented across pages"
    framing). `pattern` is a compiled regex matching the tag (bare or
    salted); when it has a capture group, a match's group(1) (the hex
    digest, if the tag was salted) is attached as `value_tag` -- see
    module docstring and find_conflicting_submission_values() below for
    what that tag is actually for."""
    entries = []
    for node in soup.find_all(string=True):
        if not isinstance(node, NavigableString):
            continue
        parent = node.parent
        if parent is None or parent.name in ("script", "style"):
            continue
        for match in pattern.finditer(str(node)):
            entry = {
                "method_type": method_type,
                "selector": css_selector(parent) or "",
                "detail": f"{match.group(0)} mentioned in page text (masked)",
            }
            if match.re.groups and match.group(1):
                entry["value_tag"] = match.group(1)
            entries.append(entry)
    return entries


def detect_submission_methods(step_id: int, dom_html: str, account_required: bool) -> List[Dict]:
    """account_required: the SAME value signals/forms.py::compute_form_fields()
    already computed for this step -- passed in, never re-derived, so this
    module has exactly one source of truth for "is an account required"
    (see module docstring)."""
    soup = parse_masked_dom(dom_html)

    entries: List[Dict] = []
    entries.extend(_form_entries(soup))
    entries.extend(_link_entries(soup, "mailto:", "email", _EMAIL_TAG_RE))
    entries.extend(_link_entries(soup, "tel:", "phone", _PHONE_TAG_RE))
    entries.extend(_placeholder_text_entries(soup, _EMAIL_TAG_RE, "email"))
    entries.extend(_placeholder_text_entries(soup, _PHONE_TAG_RE, "phone"))
    entries.extend(_placeholder_text_entries(soup, re.compile(re.escape(_PLACEHOLDER_ADDRESS)), "mail"))
    if account_required:
        entries.append({"method_type": "account", "selector": "", "detail": "account/login required"})

    for entry in entries:
        entry["step_id"] = step_id
    return entries


def find_conflicting_submission_values(entries: List[Dict]) -> List[Dict]:
    """The same-type-different-value ("Conflicting Information") check
    this module's own docstring used to say was impossible: given every
    detect_submission_methods() entry across an ENTIRE episode (call once
    per step, concatenate, pass the full list -- this function itself is
    a pure post-hoc pass, no new DOM read), flags a method_type
    (email/phone) for which more than one DISTINCT `value_tag` appears
    anywhere in the episode -- i.e. the site states two different real
    values depending on the page/step. An entry with no `value_tag`
    (webform/account entries never have one; neither does any entry from
    a legacy-v1-recorded episode, which has no per-episode salt) is
    skipped entirely -- no tag means no basis for comparison, never
    treated as "agrees with every other value"."""
    tags_by_type: Dict[str, Dict[str, List[int]]] = {}
    for entry in entries:
        tag = entry.get("value_tag")
        if not tag:
            continue
        step_ids = tags_by_type.setdefault(entry["method_type"], {}).setdefault(tag, [])
        step_ids.append(entry["step_id"])

    conflicts: List[Dict] = []
    for method_type, tags in sorted(tags_by_type.items()):
        if len(tags) <= 1:
            continue
        conflicts.append({
            "method_type": method_type,
            "value_tags": sorted(tags),
            "step_ids": sorted({step_id for ids in tags.values() for step_id in ids}),
        })
    return conflicts
