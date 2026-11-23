"""Masks sensitive form field values and URLs before they are written to
storage.

Sensitive values must never be written to disk in raw form; this module
must run BEFORE any capture is persisted (see CLAUDE.md Key Design Rules).
The broader DOM/screenshot/network masking pipeline (recorder/masking/) is
built on top of the primitives here, not the other way around -- this
module has no dependency on recorder/masking/.
"""

import re
from typing import List, Optional
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

SENSITIVE_PATTERNS = [
    "card",
    "cc",
    "cvv",
    "cvc",
    "expiry",
    "expiration",
    "pan",
    "aadhaar",
    "aadhar",
    "ssn",
    "passport",
    "account_number",
    "routing",
    "ifsc",
    "dob",
    "date_of_birth",
    "bank",
    "pin",
    "otp",
    "credit",
    "debit",
    "name",
    "address",
    # Added for the PETs-comparison pipeline's CCPA-access webforms (see
    # PLAN_PETS_COMPARISON.md): a generically-typed (type="text", not
    # type="tel") phone/mobile-ID field -- e.g. the PETs taxonomy's own
    # "Mobile Device ID" field -- was previously caught only by free-text
    # content detection (recorder/masking/patterns.py's find_phone_numbers),
    # never by this name/autocomplete path, since type="tel" fields are
    # redacted unconditionally elsewhere (recorder/masking/dom_masker.py)
    # and never needed a name-pattern entry. "tel" itself is deliberately
    # NOT added as a bare substring -- real field names like "detail"/
    # "hotel" would false-match it.
    "phone",
    "mobile",
]

SENSITIVE_FIELD_TYPES = ["password", "hidden"]

# Query param NAMES whose VALUE gets replaced with PLACEHOLDER_TOKEN (the
# key itself is kept -- redacting "?token=[TOKEN]" is more useful
# downstream than deleting the param entirely, per the same
# keep-the-shape-lose-the-value philosophy as redact_form_value below).
DEFAULT_QUERY_PARAM_DENYLIST = [
    "token",
    "session",
    "session_id",
    "sessionid",
    "sid",
    "auth",
    "authorization",
    "api_key",
    "apikey",
    "key",
    "access_token",
    "refresh_token",
    "id_token",
    "jwt",
    "otp",
    "password",
    "pwd",
    "email",
    "phone",
    "card",
    "cvv",
    "ssn",
]

PLACEHOLDER_TOKEN = "[TOKEN]"

# A single '-'/'_'-delimited part that looks like an ordinary,
# human-authored English word (2-15 letters, no digits) -- used by
# _looks_like_readable_slug below to tell a real URL slug apart from an
# opaque identifier of similar length.
_WORD_SEGMENT = re.compile(r"^[A-Za-z]{2,15}$")

# A path segment or fragment that's at least 20 chars of
# letters/digits/-/_ -- the length floor alone used to over-match real,
# readable slugs (e.g. "data-request-instructions",
# "california-privacy-notice") as opaque tokens; see
# _looks_like_opaque_token below, which is what actually decides.
_LONG_ALNUM_SEGMENT = re.compile(r"^[A-Za-z0-9_-]{20,}$")

# Query-string-style param names inside a URL FRAGMENT that indicate an
# OAuth-implicit-flow-style credential leak (e.g. "#access_token=...,
# #id_token=...") -- these are redacted regardless of length/shape,
# since the whole point is the VALUE is a secret, not that it merely
# looks opaque.
_FRAGMENT_TOKEN_PARAM_NAMES = {"access_token", "id_token", "code", "token"}


def _looks_like_readable_slug(segment: str) -> bool:
    """True if `segment` is two or more '-'/'_'-delimited parts and
    EVERY part looks like an ordinary word (_WORD_SEGMENT) -- e.g.
    "data-request-instructions" or "california-privacy-notice". A
    segment with no separator at all is never a "slug" by this
    definition (that's indistinguishable from a bare opaque identifier
    using only this check) -- it must actually look like hyphenated/
    underscored human-authored text to be exempted from redaction."""
    parts = re.split(r"[-_]", segment)
    return len(parts) >= 2 and all(_WORD_SEGMENT.match(p) for p in parts)


def _looks_like_opaque_token(segment: str) -> bool:
    """A long (20+ char), identifier-shaped run -- a session id, upload
    token, base64/hex blob, etc. -- that is NOT a readable,
    hyphen/underscore-separated slug (see _looks_like_readable_slug).

    Real bug this replaced: the old length-only heuristic
    (`^[A-Za-z0-9_-]{20,}$`, no slug check at all) redacted real,
    readable URL slugs like "data-request-instructions" (26 chars) and
    "california-privacy-notice" (25 chars) to "[TOKEN]" purely for being
    long, producing spurious mismatches against the PETs artifact's own
    (never-redacted) URLs in compare_site.py's diff. Heuristic, not a
    guarantee -- still just a length+shape check, not a dictionary
    lookup; see redact_url's own docstring."""
    return bool(_LONG_ALNUM_SEGMENT.match(segment)) and not _looks_like_readable_slug(segment)


def _looks_like_token_fragment(fragment: str) -> bool:
    """True for a URL fragment that should be redacted when STORING a
    URL (never when navigating to it -- see
    journey/pets_trajectory.py::normalize_url()'s own docstring for that
    split): an OAuth-implicit-flow-style "#access_token=..."/"#id_token=
    ..."/"#code=..." credential leak, or a bare (no "/" structure, so
    not a hash-route like "#/consumer/123") opaque-looking token. A
    real, human-readable in-page anchor (e.g.
    "#Notice-To-California-Residents") or a genuine SPA hash-route
    (e.g. "#/yP0Jyi4zet/10002") is deliberately left alone -- both are
    real, useful routing/navigation information, not a secret."""
    if not fragment:
        return False
    if "=" in fragment:
        try:
            parsed = parse_qsl(fragment, keep_blank_values=True)
        except ValueError:
            parsed = []
        if any(key.lower() in _FRAGMENT_TOKEN_PARAM_NAMES for key, _ in parsed):
            return True
    if "/" not in fragment and _looks_like_opaque_token(fragment):
        return True
    return False


def should_redact(
    field_name: str, field_type: str, autocomplete: str, patterns: Optional[List[str]] = None
) -> bool:
    if (field_type or "").strip().lower() in SENSITIVE_FIELD_TYPES:
        return True

    name = (field_name or "").lower()
    autocomplete_value = (autocomplete or "").lower()
    return any(
        pattern in name or pattern in autocomplete_value
        for pattern in (patterns if patterns is not None else SENSITIVE_PATTERNS)
    )


def redact_form_value(
    field_name: str, field_type: str, autocomplete: str, value: str, patterns: Optional[List[str]] = None
) -> str:
    if should_redact(field_name, field_type, autocomplete, patterns):
        return f"[REDACTED:{field_name}]"
    return value


def redact_url(url: str, query_param_denylist: Optional[List[str]] = None) -> str:
    """Redacts a URL before persistence: denylisted query param VALUES are
    replaced with PLACEHOLDER_TOKEN (the key is kept), path segments and
    the fragment that look like opaque/machine-generated identifiers are
    replaced the same way. Everything else -- non-denylisted query
    params, ordinary/readable path segments, a real in-page anchor or
    SPA hash-route in the fragment -- is left as-is.

    The fragment is no longer *unconditionally* dropped (changed from
    this function's own prior behavior): only a fragment that looks like
    an OAuth-implicit-flow credential leak (e.g. "#access_token=...") or
    a bare opaque token is redacted -- see _looks_like_token_fragment().
    A real SPA hash-route (e.g. "#/yP0Jyi4zet/10002", zs.com's own BigID
    consumer-request portal) or a plain in-page anchor (e.g.
    "#Notice-To-California-Residents") is real, useful navigation
    information, not a secret, and dropping it unconditionally made
    page_url_redacted silently point at the wrong (bare, unrouted) page
    for any hash-routed SPA.

    This is a scoped, disclosed heuristic: it does NOT attempt to detect
    sensitive information embedded in ordinary-looking path segments (e.g.
    "/users/12345/profile" is left unchanged), and a param not on the
    denylist is never touched even if its value happens to look sensitive.
    Used for schema v2's page_url_redacted and NetworkEvent.url_redacted
    fields (see recorder/interactive_v2.py, recorder/network_capture.py).
    """
    if not url:
        return url

    denylist = {p.lower() for p in (query_param_denylist or DEFAULT_QUERY_PARAM_DENYLIST)}
    parts = urlsplit(url)

    redacted_query = urlencode(
        [
            (key, PLACEHOLDER_TOKEN if key.lower() in denylist else value)
            for key, value in parse_qsl(parts.query, keep_blank_values=True)
        ]
    )

    redacted_path = "/".join(
        PLACEHOLDER_TOKEN if _looks_like_opaque_token(segment) else segment
        for segment in parts.path.split("/")
    )

    redacted_fragment = PLACEHOLDER_TOKEN if _looks_like_token_fragment(parts.fragment) else parts.fragment

    return urlunsplit((parts.scheme, parts.netloc, redacted_path, redacted_query, redacted_fragment))
