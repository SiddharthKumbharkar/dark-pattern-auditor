"""Form field extraction from a masked DOM snapshot (Layer 3).

Pure measurement over already-captured, masked DOM HTML -- no Playwright,
no file I/O, no LLM, no subjective judgement. Added for the
PETs-comparison pilot's privacy-rights flows (see
PLAN_PETS_COMPARISON.md): a CCPA webform needs far more field-level
detail (required-vs-optional, account/login gating, identity-verification
demands) than any existing signal captures.

Field metadata -- name/id/type/placeholder/the `required` HTML attribute
-- survives masking untouched: recorder/masking/dom_masker.py only ever
replaces a field's VALUE (and, separately, free text elsewhere on the
page), never its name/id/type/placeholder/required attributes (see that
module's own docstring). Everything this module reads is safe to read
directly off dom_snapshot_masked_path.

Requirement-status detection mirrors the PETs regulator-role prompt's own
two-step check (prompts/few_shot_role_prompting_with_CoT/
prompt_regulator_role.txt, step 5): the HTML `required` attribute first,
then a visible "*"/"required"/"optional" cue in the field's own
associated label text. That prompt's own THIRD fallback step -- clicking
"Continue"/tabbing past a field to trigger runtime validation -- needs a
live browser and can't be recovered here (no browser at evidence-
extraction time); a field whose required-ness is only revealed that way
lands on "unsure", the same honest fallback the prompt itself uses when
its own first two checks are inconclusive.

field_type values and RequirementStatus deliberately reuse the exact
vocabulary of the vendored PETs schema
(prompts/few_shot_role_prompting_with_CoT/schema.py's FieldType/
RequirementStatus) -- not a coincidence, a deliberate head start on
PLAN_PETS_COMPARISON.md's later mapping-layer work, which will vendor
that same schema unedited.
"""

import re
from typing import Dict, List, Optional

from bs4 import Tag

from signals.dom_text import css_selector, is_privacy_request_flow_field, parse_masked_dom

# input[type=...] -> PETs FieldType vocabulary. Anything not listed here
# (an unrecognized/custom input type) falls back to "other", never
# invented -- see _field_type().
_INPUT_TYPE_MAP = {
    "email": "email",
    "tel": "phone",
    "checkbox": "checkbox",
    "radio": "radio",
    "date": "date",
    "file": "file",
    "hidden": "hidden",
    "number": "number",
    "url": "url",
    "text": "text",
    "password": "text",  # a data-entry field for this module's purposes, same as the PETs taxonomy treats it
    "search": "text",
}

# Inputs that trigger an action rather than hold data -- never counted as
# a "field" at all (the PETs taxonomy's own FormField has no concept of a
# submit button either).
_NON_FIELD_INPUT_TYPES = {"submit", "button", "reset", "image"}

_REQUIRED_MARK_PATTERN = re.compile(r"[*✱⁎]|\brequired\b", re.IGNORECASE)
_OPTIONAL_MARK_PATTERN = re.compile(r"\boptional\b", re.IGNORECASE)

# Phrases indicating this flow requires creating/having an account --
# Forced Registration's own evidence. Deliberately phrase-based (not just
# "a password field exists"): a password field alone can legitimately
# belong to an OPTIONAL account-creation offer presented alongside a
# guest path (see the PETs taxonomy's own "submit your request as a
# guest" example) -- the phrase is what signals the flow ITSELF requires
# it, not merely offers it.
_ACCOUNT_REQUIRED_PHRASES = [
    re.compile(r"create (your |an )?account", re.IGNORECASE),
    re.compile(r"create a (free )?(user )?profile", re.IGNORECASE),
    re.compile(r"sign up for an account", re.IGNORECASE),
    re.compile(r"register (for )?(an )?account", re.IGNORECASE),
    re.compile(r"log\s?in to (continue|proceed)", re.IGNORECASE),
]

# Verification-demand phrases, seeded from the PETs taxonomy's own
# "Creating Barriers" examples (government ID, device-level technical
# identifiers) -- real, observed instances of this pattern, not a
# speculative list.
_VERIFICATION_DEMAND_PHRASES = [
    "driver's license",
    "drivers license",
    "government-issued id",
    "government issued id",
    "social security",
    "passport",
    "proof of identity",
    "screenshot of your cookies",
    "advertising identifier",
    "mobile advertising id",
    "mobile device id",
    "biometric",
    "facial verification",
]

# Real false positives found on zs.com and tunnldata.com (PLAN_PETS_
# COMPARISON.md's forms.py fix writeup): "biometric"/"social security"
# matched inside a CCPA "categories of personal information we collect"
# disclosure list (no actual demand being made of the request-submitter
# at all), and `account_required` matched a NEGATED sentence ("We do
# NOT ... create a profile about you") and a CONDITIONAL one ("IF you
# sign up for a Tunnl account..."), neither of which demands anything
# of anyone. Both _VERIFICATION_DEMAND_PHRASES and
# _ACCOUNT_REQUIRED_PHRASES are now only matched inside a sentence that
# (a) also contains demand-context language -- the page is actually
# asking the reader to DO something to make/verify a request, not just
# disclosing a data category -- and (b) is not negated or conditionally
# framed. A bare data-category list structurally lacks (a) already (it
# never says "submit"/"request"/"verify" at all), so this one rule
# covers both real cases without a separate category-list detector.
_SENTENCE_SPLIT_PATTERN = re.compile(r"[.!?]+")
_DEMAND_CONTEXT_PATTERN = re.compile(r"\b(?:request|submit|verify|verification)\b|in order to process", re.IGNORECASE)
_NEGATION_PATTERN = re.compile(r"\b(?:not|never|cannot|no|none|nothing|without)\b|n't\b", re.IGNORECASE)
_CONDITIONAL_PATTERN = re.compile(r"\bif\s+you\b", re.IGNORECASE)


def _demand_context_text(full_text: str) -> str:
    """The subset of `full_text`, re-joined, made up of sentences that
    plausibly describe an actual demand on the request-submitter: they
    mention demand-context language (request/submit/verify/"in order to
    process") and are neither negated nor conditionally framed ("if
    you..."). See the module-level comment above
    _VERIFICATION_DEMAND_PHRASES for the real false positives this
    exists to exclude. Phrase/regex matching against THIS text, instead
    of the page's raw full_text, is what makes verification_demand_phrases
    and account_required demand-context-aware."""
    sentences = _SENTENCE_SPLIT_PATTERN.split(full_text)
    return " ".join(
        s for s in sentences
        if _DEMAND_CONTEXT_PATTERN.search(s) and not _NEGATION_PATTERN.search(s) and not _CONDITIONAL_PATTERN.search(s)
    )


def is_data_entry_field(tag: Tag) -> bool:
    """True if `tag` is itself a real data-entry field (not a submit/
    button/reset/image control, and not some other, unrelated tag) --
    exposed for signals/submission_methods.py, which needs to check
    "does this <form> contain at least one real field" without
    re-deriving the FieldType classification itself. See _field_type's
    own classification, which this is a thin boolean wrapper over."""
    return _field_type(tag) is not None


def _field_type(tag: Tag) -> Optional[str]:
    """Returns None for a non-field input (submit/button/reset/image) --
    the caller skips it entirely, matching the PETs FormField shape,
    which has no concept of a submit control."""
    name = tag.name
    if name == "textarea":
        return "textarea"
    if name == "select":
        return "select"
    if name != "input":
        return None
    input_type = (tag.get("type") or "text").strip().lower()
    if input_type in _NON_FIELD_INPUT_TYPES:
        return None
    return _INPUT_TYPE_MAP.get(input_type, "other")


def _associated_label_text(tag: Tag, soup) -> str:
    """The text most likely to carry a "*"/"required"/"optional" cue for
    this field: an explicit <label for=id>, else a wrapping <label>, else
    the nearest preceding text sibling within the same parent (a common
    un-labeled pattern real forms use) -- in that priority order, the
    first one found, never combined (combining risks picking up an
    unrelated "*" from a sibling field's own label)."""
    field_id = tag.get("id")
    if field_id:
        label = soup.find("label", attrs={"for": field_id})
        if label is not None:
            return label.get_text(" ", strip=True)

    parent_label = tag.find_parent("label")
    if parent_label is not None:
        return parent_label.get_text(" ", strip=True)

    prev = tag.find_previous_sibling(string=True)
    if prev and prev.strip():
        return prev.strip()

    return ""


def _requirement_status(tag: Tag, label_text: str) -> str:
    if tag.has_attr("required") or (tag.get("aria-required") or "").strip().lower() == "true":
        return "required"
    if _REQUIRED_MARK_PATTERN.search(label_text):
        return "required"
    if _OPTIONAL_MARK_PATTERN.search(label_text):
        return "optional"
    return "unsure"


def _field_name(tag: Tag) -> str:
    return tag.get("name") or tag.get("id") or tag.get("placeholder") or ""


def compute_form_fields(step_id: int, dom_html: str) -> Dict:
    """Returns {step_id, fields, account_required, verification_demand_phrases}
    for one step's masked DOM. `fields` is empty (not omitted) when no
    data-entry field exists on this step -- a legitimate "nothing here",
    same convention every other per-step evidence list in this codebase
    uses."""
    soup = parse_masked_dom(dom_html)

    fields: List[Dict] = []
    for tag in soup.find_all(["input", "select", "textarea"]):
        field_type = _field_type(tag)
        if field_type is None:
            continue
        if not is_privacy_request_flow_field(tag):
            continue
        label_text = _associated_label_text(tag, soup)
        fields.append({
            "selector": css_selector(tag) or "",
            "field_name": _field_name(tag),
            "field_type": field_type,
            "requirement_status": _requirement_status(tag, label_text),
        })

    full_text = soup.get_text(" ")
    demand_text = _demand_context_text(full_text)
    account_required = any(p.search(demand_text) for p in _ACCOUNT_REQUIRED_PHRASES) or any(
        (tag.get("type") or "").lower() == "password" and is_privacy_request_flow_field(tag)
        for tag in soup.find_all("input")
    )
    verification_demand_phrases = sorted(
        {phrase for phrase in _VERIFICATION_DEMAND_PHRASES if phrase in demand_text.lower()}
    )

    return {
        "step_id": step_id,
        "fields": fields,
        "account_required": account_required,
        "verification_demand_phrases": verification_demand_phrases,
    }
