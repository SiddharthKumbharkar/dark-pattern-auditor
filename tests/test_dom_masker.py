"""Tests for recorder/masking/dom_masker.py.

No browser needed -- mask_dom_html takes a plain HTML string and a list of
plain dicts for form-field metadata.
"""

from recorder.masking.dom_masker import mask_dom_html
from recorder.masking.placeholders import (
    PLACEHOLDER_ADDRESS,
    PLACEHOLDER_CARD,
    PLACEHOLDER_EMAIL,
    PLACEHOLDER_PASSWORD,
    PLACEHOLDER_PHONE,
)


def _masked(html, form_fields=None):
    return mask_dom_html(html, form_fields or []).masked_html


# -- ALLOWLIST: every preserved category must survive masking unchanged --


def test_price_text_survives():
    html = "<p>Rs. 8,999</p>"
    assert "Rs. 8,999" in _masked(html)


def test_currency_amount_survives():
    html = "<p>₹1,299.00</p>"
    assert "₹1,299.00" in _masked(html)


def test_countdown_timer_element_survives():
    html = '<div class="countdown-timer" id="deal-timer">Ends in 02:15:00</div>'
    assert "Ends in 02:15:00" in _masked(html)


def test_scarcity_text_survives():
    html = "<p>Only 2 left in stock!</p>"
    assert "Only 2 left in stock!" in _masked(html)


def test_social_proof_text_survives():
    html = "<p>3 people are viewing this</p>"
    assert "3 people are viewing this" in _masked(html)


def test_urgency_copy_survives():
    html = "<p>Hurry, offer expires soon!</p>"
    result = _masked(html)
    assert "Hurry" in result
    assert "offer expires" in result


def test_button_label_survives():
    html = '<button type="button">Add to cart</button>'
    assert "Add to cart" in _masked(html)


def test_button_label_with_phone_shaped_text_still_survives():
    # Whole-node structural allowlist: a button's role protects its own
    # text even if it happens to contain a phone-shaped number.
    html = '<button type="button">Call 555-999-8888 now</button>'
    assert "555-999-8888" in _masked(html)


def test_cookie_consent_banner_text_survives():
    html = '<div class="cookie-consent-banner">We use cookies to improve your experience.</div>'
    assert "We use cookies to improve your experience." in _masked(html)


def test_heading_survives():
    html = "<h1>Sound that disappears into the moment.</h1>"
    assert "Sound that disappears into the moment." in _masked(html)


def test_error_message_survives():
    html = '<div class="error-message" role="alert">Please enter a valid quantity.</div>'
    assert "Please enter a valid quantity." in _masked(html)


def test_allowlisted_phrase_survives_even_when_mixed_with_real_pii_in_the_same_node():
    # Span-level protection: the scarcity phrase itself is untouched, but
    # the email in the SAME text node is still redacted -- whole-node
    # exemption would leak the email here.
    html = "<p>Only 2 left in stock! Contact support@example.com for help.</p>"
    result = _masked(html)
    assert "Only 2 left in stock!" in result
    assert "support@example.com" not in result
    assert PLACEHOLDER_EMAIL in result


# -- DENYLIST: PII content -------------------------------------------------


def test_email_in_plain_text_is_redacted():
    html = "<p>Contact us at jane.doe@example.com</p>"
    result = _masked(html)
    assert "jane.doe@example.com" not in result
    assert PLACEHOLDER_EMAIL in result


def test_phone_number_in_plain_text_is_redacted():
    html = "<p>Call 555-123-4567 for support</p>"
    result = _masked(html)
    assert "555-123-4567" not in result
    assert PLACEHOLDER_PHONE in result


def test_short_numbers_are_not_treated_as_phone_numbers():
    html = "<p>Order #12345 confirmed. Quantity: 3</p>"
    result = _masked(html)
    assert result == html  # nothing redacted -- too short to be a phone number


def test_luhn_valid_card_number_is_redacted():
    html = "<p>Card on file: 4111 1111 1111 1111</p>"
    result = _masked(html)
    assert "4111 1111 1111 1111" not in result
    assert PLACEHOLDER_CARD in result


def test_luhn_invalid_digit_sequence_is_not_treated_as_a_card():
    # Same length/grouping as a real card number but fails the Luhn
    # checksum -- must not be labeled [CARD]. It's still a long digit
    # run, though, so the phone heuristic legitimately claims it instead
    # (this tool favors an occasional over-redaction of a non-PII
    # reference-shaped number over under-redacting real PII).
    html = "<p>Reference: 1234 5678 9012 3456</p>"
    result = _masked(html)
    assert PLACEHOLDER_CARD not in result
    assert "1234 5678 9012 3456" not in result


def test_address_like_text_is_redacted():
    html = "<p>Ship to: 42 Main Street, Apt 4B</p>"
    result = _masked(html)
    assert "42 Main Street" not in result
    assert PLACEHOLDER_ADDRESS in result


def test_plain_text_with_no_pii_and_no_allowlist_match_is_untouched():
    html = "<p>Free shipping on orders over Rs. 500 within India.</p>"
    result = _masked(html)
    assert "Free shipping on orders over Rs. 500 within India." in result


# -- DENYLIST: form fields ---------------------------------------------


def _field(selector, name, field_type, autocomplete="", has_value=True, box=None):
    return {
        "selector": selector,
        "name": name,
        "id": "",
        "type": field_type,
        "autocomplete": autocomplete,
        "has_value": has_value,
        "bounding_box": box or {"x": 0, "y": 0, "width": 10, "height": 10},
    }


def test_password_type_field_is_redacted_unconditionally():
    html = '<input type="password" name="pwd">'
    result = mask_dom_html(html, [_field("input", "pwd", "password")])
    assert PLACEHOLDER_PASSWORD in result.masked_html
    assert "password_field" in result.redaction_kinds


def test_email_type_field_is_redacted_unconditionally():
    html = '<input type="email" name="email">'
    result = mask_dom_html(html, [_field("input", "email", "email")])
    assert PLACEHOLDER_EMAIL in result.masked_html
    assert "email_field" in result.redaction_kinds


def test_tel_type_field_is_redacted_unconditionally():
    html = '<input type="tel" name="phone">'
    result = mask_dom_html(html, [_field("input", "phone", "tel")])
    assert PLACEHOLDER_PHONE in result.masked_html
    assert "tel_field" in result.redaction_kinds


def test_hidden_type_field_is_redacted_unconditionally_regardless_of_name():
    # "hidden" isn't in dom_masker's own type->placeholder map (only
    # password/email/tel are) -- it's caught via should_redact()'s
    # SENSITIVE_FIELD_TYPES fallback instead, so it lands as a generic
    # [REDACTED:<name>] / "sensitive_field", not a typed placeholder.
    html = '<input type="hidden" name="csrf_token" value="abc123">'
    result = mask_dom_html(html, [_field("input", "csrf_token", "hidden")])
    assert "[REDACTED:csrf_token]" in result.masked_html
    assert "abc123" not in result.masked_html
    assert "sensitive_field" in result.redaction_kinds


def test_denylisted_field_name_is_redacted():
    html = '<input type="text" name="card_number">'
    result = mask_dom_html(html, [_field("input", "card_number", "text")])
    assert "[REDACTED:card_number]" in result.masked_html
    assert "sensitive_field" in result.redaction_kinds


def test_configurable_field_denylist_overrides_default():
    html = '<input type="text" name="custom_secret">'
    result = mask_dom_html(html, [_field("input", "custom_secret", "text")], field_denylist=["custom_secret"])
    assert "[REDACTED:custom_secret]" in result.masked_html


def test_field_with_no_value_is_left_alone():
    html = '<input type="password" name="pwd">'
    result = mask_dom_html(html, [_field("input", "pwd", "password", has_value=False)])
    assert result.redaction_kinds == []


def test_unrelated_field_is_not_redacted():
    html = '<input type="number" name="quantity" value="3">'
    result = mask_dom_html(html, [_field("input", "quantity", "number")])
    # BeautifulSoup re-serializes (attribute order, self-closing syntax),
    # so this checks semantic content rather than byte-identical HTML.
    assert 'value="3"' in result.masked_html
    assert result.redaction_kinds == []


def test_form_field_box_is_returned_for_screenshot_masking():
    html = '<input type="password" name="pwd">'
    box = {"x": 10, "y": 20, "width": 100, "height": 30}
    result = mask_dom_html(html, [_field("input", "pwd", "password", box=box)])
    assert box in result.redacted_boxes


def test_textarea_value_is_redacted_as_element_text_not_attribute():
    html = '<textarea name="shipping_address">secret address contents</textarea>'
    result = mask_dom_html(html, [_field("textarea", "shipping_address", "text", has_value=True)])
    assert "secret address contents" not in result.masked_html


# -- mailto:/tel: href attribute masking (_mask_href_links) ------------------
# A real email/phone number in an <a href> is independent of the link's own
# visible text (already covered by the text-node pass above) -- this closes
# a separate gap: attribute values were never touched by that pass at all.


def test_mailto_href_address_is_masked():
    html = '<a href="mailto:jane@example.com">Email us</a>'
    result = mask_dom_html(html)
    assert "jane@example.com" not in result.masked_html
    assert f"mailto:{PLACEHOLDER_EMAIL}" in result.masked_html


def test_tel_href_number_is_masked():
    html = '<a href="tel:+18005551234">Call us</a>'
    result = mask_dom_html(html)
    assert "+18005551234" not in result.masked_html
    assert f"tel:{PLACEHOLDER_PHONE}" in result.masked_html


def test_mailto_href_masking_is_case_insensitive():
    html = '<a href="MAILTO:Jane@Example.com">Email us</a>'
    result = mask_dom_html(html)
    assert "Jane@Example.com" not in result.masked_html


def test_href_masking_reported_in_redaction_kinds():
    html = '<a href="mailto:jane@example.com">Email us</a>'
    result = mask_dom_html(html)
    assert "email" in result.redaction_kinds


def test_non_mailto_tel_href_is_left_alone():
    html = '<a href="https://example.com/privacy">Privacy Policy</a>'
    result = mask_dom_html(html)
    assert result.masked_html.count('href="https://example.com/privacy"') == 1


def test_mailto_link_visible_text_also_still_masked_independently():
    # the href fix is additive to, not a replacement for, the existing
    # text-node masking pass -- both the attribute AND the visible text
    # (when it's itself a raw address) must come out masked.
    html = '<a href="mailto:jane@example.com">jane@example.com</a>'
    result = mask_dom_html(html)
    assert "jane@example.com" not in result.masked_html
    assert PLACEHOLDER_EMAIL in result.masked_html


# -- fix 2: salted-hash tags for non-form-input email/phone mentions -------
# (PLAN_PETS_COMPARISON.md's fix-2 writeup.) Form-input masking (above)
# stays bare regardless of salt -- these tests only cover hrefs/text.


def test_salt_none_keeps_bare_placeholder_for_href():
    html = '<a href="mailto:jane@example.com">Email us</a>'
    result = mask_dom_html(html, salt=None)
    assert f"mailto:{PLACEHOLDER_EMAIL}" in result.masked_html


def test_salt_given_produces_salted_tag_for_href():
    html = '<a href="mailto:jane@example.com">Email us</a>'
    result = mask_dom_html(html, salt="episode-salt-1")
    assert "jane@example.com" not in result.masked_html
    assert PLACEHOLDER_EMAIL not in result.masked_html  # bare tag must not leak through
    assert "mailto:[EMAIL#" in result.masked_html


def test_salt_given_produces_salted_tag_for_text_mention():
    html = "<p>Call us at 555-123-4567 any time.</p>"
    result = mask_dom_html(html, salt="episode-salt-1")
    assert "555-123-4567" not in result.masked_html
    assert PLACEHOLDER_PHONE not in result.masked_html
    assert "[PHONE#" in result.masked_html


def test_same_value_same_salt_produces_the_same_tag():
    # No trailing punctuation right after the number in the text node --
    # find_phone_numbers()'s span can otherwise swallow a trailing "."
    # into the match, which would (correctly) hash a different raw
    # substring than the href's own exact value; this test is about the
    # salting being deterministic for the SAME raw substring, not about
    # phone-number format normalization (out of scope).
    html = (
        '<p>Call 555-123-4567 today</p>'
        '<a href="tel:555-123-4567">Call us</a>'
    )
    result = mask_dom_html(html, salt="episode-salt-1")
    import re

    tags = set(re.findall(r"\[PHONE#[0-9a-f]{4}\]", result.masked_html))
    assert len(tags) == 1  # the same real number, mentioned twice, tags identically


def test_different_values_same_salt_produce_different_tags():
    html = "<p>Call 555-123-4567 or 555-999-0000.</p>"
    result = mask_dom_html(html, salt="episode-salt-1")
    import re

    tags = set(re.findall(r"\[PHONE#[0-9a-f]{4}\]", result.masked_html))
    assert len(tags) == 2


def test_same_value_different_salt_produces_a_different_tag():
    html = "<p>Call 555-123-4567.</p>"
    tag_a = mask_dom_html(html, salt="episode-salt-1").masked_html
    tag_b = mask_dom_html(html, salt="episode-salt-2").masked_html
    assert tag_a != tag_b


def test_form_input_email_field_stays_bare_even_with_a_salt():
    from recorder.masking.dom_masker import mask_dom_html as _mask

    html = '<input id="email-field" type="email" name="email" value="x" />'
    result = _mask(html, form_fields=[{"selector": "#email-field", "type": "email", "has_value": True}], salt="s")
    assert PLACEHOLDER_EMAIL in result.masked_html  # unchanged -- form-input masking never sees the salt
