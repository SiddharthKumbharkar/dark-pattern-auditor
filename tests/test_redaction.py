from urllib.parse import parse_qsl, urlsplit

import pytest

from recorder.redaction import (
    DEFAULT_QUERY_PARAM_DENYLIST,
    PLACEHOLDER_TOKEN,
    SENSITIVE_FIELD_TYPES,
    SENSITIVE_PATTERNS,
    redact_form_value,
    redact_url,
    should_redact,
)


def test_card_number_field_is_redacted():
    assert should_redact("card_number", "text", "cc-number") is True
    assert redact_form_value("card_number", "text", "cc-number", "4111111111111111") == "[REDACTED:card_number]"


def test_password_type_is_redacted():
    assert should_redact("secret", "password", "") is True
    assert redact_form_value("secret", "password", "", "hunter2") == "[REDACTED:secret]"


def test_name_field_is_redacted():
    # "name" is an explicit denylist entry (a person's name is PII) --
    # this deliberately changed from an earlier version of this module
    # that did not redact name fields.
    assert should_redact("full_name", "text", "name") is True
    assert redact_form_value("full_name", "text", "name", "Jane Doe") == "[REDACTED:full_name]"


def test_unrelated_field_is_not_redacted():
    assert should_redact("quantity", "number", "") is False
    assert redact_form_value("quantity", "number", "", "3") == "3"


def test_generically_typed_phone_field_is_redacted_by_name():
    # A CCPA-webform phone field (the PETs taxonomy's own "Mobile Device
    # ID" example) often isn't type="tel" -- which is redacted
    # unconditionally elsewhere (recorder/masking/dom_masker.py) but only
    # for that exact type. Before "phone"/"mobile" were added to
    # SENSITIVE_PATTERNS, a type="text" field named "phone_number" fell
    # through every path: not type="tel", not free-text content (a field
    # NAME isn't page text), not on this name/autocomplete denylist.
    assert should_redact("phone_number", "text", "") is True
    assert should_redact("mobile_device_id", "text", "") is True
    assert redact_form_value("phone_number", "text", "", "555-123-4567") == "[REDACTED:phone_number]"


def test_bare_tel_substring_is_not_on_the_denylist():
    # "tel" is deliberately NOT a bare substring entry -- "detail"/"hotel"
    # would false-match. type="tel" fields are still redacted
    # unconditionally via a separate path (recorder/masking/dom_masker.py).
    # ("hotel_reservation_detail" avoids every OTHER denylist substring too
    # -- e.g. "name" -- so this test isn't accidentally passing for the
    # wrong reason.)
    assert should_redact("hotel_reservation_detail", "text", "") is False


def test_email_field_is_not_redacted_by_should_redact_alone():
    # should_redact() is field-name/type/autocomplete-based; a field
    # literally typed/named "email" is not on the SENSITIVE_PATTERNS list
    # itself -- but recorder/masking/dom_masker.py separately redacts
    # type="email" inputs unconditionally (see test_dom_masker.py).
    assert should_redact("email", "email", "email") is False
    assert redact_form_value("email", "email", "email", "jane@example.com") == "jane@example.com"


# -- every SENSITIVE_PATTERNS / SENSITIVE_FIELD_TYPES entry, not just a
# couple -- "each PII type redacted" means every one on the list, since
# a pattern silently dropped from the denylist wouldn't fail any test
# that only checks a hand-picked few. -------------------------------


@pytest.mark.parametrize("pattern", SENSITIVE_PATTERNS)
def test_every_sensitive_pattern_triggers_redaction_as_a_field_name(pattern):
    # A field literally NAMED after the denylist entry must be caught --
    # covers card, cc, cvv, cvc, expiry, expiration, pan, aadhaar, aadhar,
    # ssn, passport, account_number, routing, ifsc, dob, date_of_birth,
    # bank, pin, otp, credit, debit, name, address (every entry, in the
    # order SENSITIVE_PATTERNS actually lists them, driven by the list
    # itself so a future addition/removal is automatically covered).
    assert should_redact(pattern, "text", "") is True
    assert redact_form_value(pattern, "text", "", "some-value") == f"[REDACTED:{pattern}]"


@pytest.mark.parametrize("pattern", SENSITIVE_PATTERNS)
def test_every_sensitive_pattern_also_matches_via_autocomplete_attribute(pattern):
    # The same denylist is checked against BOTH field name and
    # autocomplete -- a field named something generic but whose
    # autocomplete hints at the sensitive category must still be caught.
    assert should_redact("field1", "text", pattern) is True


@pytest.mark.parametrize("field_type", SENSITIVE_FIELD_TYPES)
def test_every_sensitive_field_type_is_redacted_unconditionally(field_type):
    # Both "password" and "hidden" must be redacted regardless of name --
    # a field's TYPE alone is enough, no name/autocomplete match needed.
    assert should_redact("anything", field_type, "") is True
    assert redact_form_value("anything", field_type, "", "raw-value") == "[REDACTED:anything]"


@pytest.mark.parametrize("param", DEFAULT_QUERY_PARAM_DENYLIST)
def test_every_denylisted_query_param_value_is_replaced(param):
    result = redact_url(f"https://x.test/?{param}=secretvalue&kept=1")
    query = dict(parse_qsl(urlsplit(result).query))
    assert query[param] == PLACEHOLDER_TOKEN
    assert query["kept"] == "1"


def _query_dict(url: str) -> dict:
    return dict(parse_qsl(urlsplit(url).query))


def test_redact_url_replaces_denylisted_query_param_values_only():
    result = redact_url("https://shop.example.com/cart?session=abc123&email=a@b.com&qty=2")
    query = _query_dict(result)
    assert query["session"] == PLACEHOLDER_TOKEN
    assert query["email"] == PLACEHOLDER_TOKEN
    assert query["qty"] == "2"  # not denylisted -- kept as-is
    assert urlsplit(result).path == "/cart"


def test_redact_url_redacts_a_token_like_fragment():
    # Changed from this function's own prior behavior (unconditionally
    # dropping the whole fragment) -- see redact_url's own docstring: an
    # OAuth-implicit-flow-style "#access_token=..." is still redacted,
    # but a real SPA hash-route or in-page anchor is no longer collateral
    # damage (see test_redact_url_keeps_a_real_hash_route_fragment and
    # test_redact_url_keeps_a_readable_anchor_fragment below).
    result = redact_url("https://api.example.com/track/beacon?uid=42#access_token=abc")
    assert result == "https://api.example.com/track/beacon?uid=42#[TOKEN]"
    assert _query_dict(result)["uid"] == "42"


def test_redact_url_keeps_a_real_hash_route_fragment():
    # Real case: zs.com's own BigID consumer-request portal. Stripping
    # this made replay navigate to the bare, unrouted app root instead
    # of the real form.
    result = redact_url("https://zs.bigidprivacy.cloud/consumer/#/yP0Jyi4zet/10002")
    assert result == "https://zs.bigidprivacy.cloud/consumer/#/yP0Jyi4zet/10002"


def test_redact_url_keeps_a_readable_anchor_fragment():
    # Real case: tunnldata.com's own privacy-policy page anchor.
    result = redact_url("https://www.tunnldata.com/privacy-policy#Notice-To-California-Residents")
    assert result == "https://www.tunnldata.com/privacy-policy#Notice-To-California-Residents"


def test_redact_url_redacts_a_bare_opaque_fragment():
    result = redact_url("https://example.com/page#aZ9kQ2mN7pX4wR8tL1vC")
    assert result == "https://example.com/page#[TOKEN]"


def test_redact_url_leaves_clean_url_unchanged():
    assert redact_url("https://shop.example.com/product/123") == "https://shop.example.com/product/123"


def test_redact_url_leaves_short_path_segments_alone():
    # A short numeric id is ordinary URL structure, not an opaque token.
    assert redact_url("https://shop.example.com/users/12345/profile") == "https://shop.example.com/users/12345/profile"


def test_redact_url_redacts_opaque_looking_path_segments():
    result = redact_url("https://shop.example.com/reset-password/aZ9fK3mQ7pL2xR8vN4tB6yC1wD5sH0j")
    segments = urlsplit(result).path.split("/")
    assert segments[-1] == PLACEHOLDER_TOKEN
    assert segments[1] == "reset-password"


def test_redact_url_keeps_a_readable_hyphenated_slug_wunderkind():
    # Real bug: the old length-only heuristic redacted this real,
    # readable page slug (26 chars) purely for being long, causing a
    # spurious compare_site.py mismatch against the PETs artifact's own
    # (never-redacted) URL for the exact same page.
    result = redact_url("https://www.wunderkind.co/privacy/data-request-instructions/")
    assert result == "https://www.wunderkind.co/privacy/data-request-instructions/"


def test_redact_url_keeps_a_readable_hyphenated_slug_zs_com():
    result = redact_url("https://www.zs.com/compliance/california-privacy-notice")
    assert result == "https://www.zs.com/compliance/california-privacy-notice"


def test_redact_url_still_redacts_a_real_base64_looking_id_tunnldata():
    # Real case: tunnldata.com's own base64-looking request id -- no
    # hyphens/underscores at all, so it's never mistaken for a readable
    # slug by _looks_like_readable_slug's own "must have a separator"
    # rule.
    result = redact_url("https://privacy.tunnldata.com/privacy-request/MDpkZWZhdWx0X2FjY2Vzc19wb2xpY3k")
    segments = urlsplit(result).path.split("/")
    assert segments[-1] == PLACEHOLDER_TOKEN
    assert "privacy-request" in segments


def test_redact_url_custom_denylist_overrides_default():
    result = redact_url("https://x.test/?qty=2&custom=secret", query_param_denylist=["custom"])
    query = _query_dict(result)
    assert query["custom"] == PLACEHOLDER_TOKEN
    assert query["qty"] == "2"


def test_redact_url_handles_empty_and_none():
    assert redact_url("") == ""
    assert redact_url(None) is None
