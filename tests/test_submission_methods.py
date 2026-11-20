from signals.submission_methods import detect_submission_methods


def _types(dom_html, account_required=False):
    return [e["method_type"] for e in detect_submission_methods(1, dom_html, account_required)]


def test_form_with_a_real_field_is_a_webform():
    entries = detect_submission_methods(1, '<form><input name="email" type="email"></form>', False)
    webforms = [e for e in entries if e["method_type"] == "webform"]
    assert len(webforms) == 1
    assert "1 field" in webforms[0]["detail"]


def test_form_with_no_real_fields_is_not_a_webform():
    entries = detect_submission_methods(1, '<form><input type="submit" value="Go"></form>', False)
    assert not any(e["method_type"] == "webform" for e in entries)


def test_mailto_link_detected_as_email_without_reading_the_address():
    entries = detect_submission_methods(1, '<a href="mailto:privacy@example.com">Email us</a>', False)
    email_entries = [e for e in entries if e["method_type"] == "email"]
    assert len(email_entries) == 1
    assert "privacy@example.com" not in str(email_entries[0])  # address itself never surfaced


def test_tel_link_detected_as_phone():
    assert "phone" in _types('<a href="tel:+18005551234">Call us</a>')


def test_masked_email_placeholder_in_text_detected():
    assert "email" in _types("<p>Contact us at [EMAIL] for assistance.</p>")


def test_masked_phone_placeholder_in_text_detected():
    assert "phone" in _types("<p>Call [PHONE] with questions.</p>")


def test_masked_address_placeholder_detected_as_mail_method():
    assert "mail" in _types("<p>Write to us at [ADDRESS].</p>")


def test_two_distinct_email_mentions_produce_two_entries():
    html = "<p>Contact [EMAIL].</p><p>Or try [EMAIL] again.</p>"
    entries = [e for e in detect_submission_methods(1, html, False) if e["method_type"] == "email"]
    assert len(entries) == 2


def test_account_required_flag_adds_an_account_entry():
    entries = detect_submission_methods(1, "<p>no forms here</p>", True)
    assert any(e["method_type"] == "account" for e in entries)


def test_account_required_false_adds_no_account_entry():
    entries = detect_submission_methods(1, "<p>no forms here</p>", False)
    assert not any(e["method_type"] == "account" for e in entries)


def test_every_entry_carries_the_step_id():
    entries = detect_submission_methods(7, '<form><input name="q" type="text"></form>', True)
    assert all(e["step_id"] == 7 for e in entries)


def test_no_methods_present_returns_empty_list():
    assert detect_submission_methods(1, "<p>Nothing relevant here.</p>", False) == []


def test_recorder_overlay_note_input_never_counted_as_a_webform():
    html = (
        '<div id="__dpa_overlay__"><form><input id="__dpa_note_input__" type="text" '
        'placeholder="note... (Enter to save)"></form></div>'
    )
    assert detect_submission_methods(1, html, False) == []
