"""Typed placeholders the masker substitutes for redacted content.

Never blank redacted content -- a stable, typed placeholder lets
downstream signal extraction still see that a field existed and roughly
what kind it was (e.g. "[EMAIL]" vs "[CARD]" vs bare deletion).

Form-INPUT field values keep the plain bare tags (PLACEHOLDER_EMAIL/
PLACEHOLDER_PHONE below) -- unchanged, per PLAN_PETS_COMPARISON.md's
fix-2 writeup: a form field being redacted has nothing to do with
whether its value needs to be compared across pages.

Non-form-input email/phone mentions -- mailto:/tel: href attribute
values and on-page contact text -- instead get a SALTED-HASH tag
(salted_placeholder() below), e.g. "[PHONE#3fa1]", so two mentions of the
SAME real value produce the SAME tag and two mentions of DIFFERENT real
values produce DIFFERENT tags, within one episode (same salt), without
the real value ever being stored. This is what makes
signals/submission_methods.py's same-type-different-value ("Conflicting
Information") check possible at all -- comparing two bare "[PHONE]"
tags can never tell two different phone numbers apart.
"""

import hashlib
import re
from collections import Counter
from typing import Dict, List

from recorder.redaction import PLACEHOLDER_TOKEN

PLACEHOLDER_EMAIL = "[EMAIL]"
PLACEHOLDER_PHONE = "[PHONE]"
PLACEHOLDER_CARD = "[CARD]"
PLACEHOLDER_ADDRESS = "[ADDRESS]"
PLACEHOLDER_PASSWORD = "[PASSWORD]"

# Hex digest length for salted_placeholder()'s tag -- 4 hex chars (16 bits,
# 65536 buckets) is plenty to distinguish a handful of distinct real values
# within one episode while keeping the tag short; this is an identity
# fingerprint for comparison, not a security control, so collision risk at
# this scale is an accepted, disclosed tradeoff, not an oversight.
_SALTED_TAG_DIGEST_LENGTH = 4

# Matches any salted_placeholder() output -- used to recognize (not
# un-hash) a contact-info tag already embedded in masked text, e.g. by
# signals/submission_methods.py's detection and by verify_masking.py's/
# masker.py's own PII self-check (a hex digest must never itself be
# mistaken for leftover PII).
SALTED_PLACEHOLDER_PATTERN = re.compile(r"\[(?:EMAIL|PHONE)#[0-9a-f]{" + str(_SALTED_TAG_DIGEST_LENGTH) + r"}\]")


def salted_placeholder(kind: str, raw_value: str, salt: str) -> str:
    """kind: "EMAIL" or "PHONE". Deterministic within one (salt, raw_value)
    pair -- same real value, same salt (i.e. same episode) -> same tag,
    always; different real value -> a different tag with overwhelming
    probability. The raw value is never retained anywhere -- only this
    one-way digest is. salt is never the raw value either -- it's a
    per-episode random token (see recorder/interactive_v2.py), stored in
    episode.privacy.masking_salt so the masking is reproducible/auditable,
    without that storage ever letting anyone recover a real value from a
    tag (SHA-256 is not reversible, and the salt alone proves nothing
    about any specific value)."""
    digest = hashlib.sha256((salt + raw_value).encode("utf-8")).hexdigest()[:_SALTED_TAG_DIGEST_LENGTH]
    return f"[{kind}#{digest}]"


__all__ = [
    "PLACEHOLDER_EMAIL",
    "PLACEHOLDER_PHONE",
    "PLACEHOLDER_CARD",
    "PLACEHOLDER_ADDRESS",
    "PLACEHOLDER_PASSWORD",
    "PLACEHOLDER_TOKEN",
    "SALTED_PLACEHOLDER_PATTERN",
    "salted_placeholder",
    "tally_redactions",
]


def tally_redactions(step_id: int, kinds: List[str]) -> List[Dict]:
    """Collapses a flat list of redaction "kind" strings for one step into
    the {step_id, kind, count} shape episode.privacy.redactions_applied
    uses, sorted for stable output."""
    counts = Counter(kinds)
    return [
        {"step_id": step_id, "kind": kind, "count": count}
        for kind, count in sorted(counts.items())
    ]
