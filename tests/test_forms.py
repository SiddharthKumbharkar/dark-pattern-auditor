from signals.forms import compute_form_fields


def _fields(dom_html):
    return compute_form_fields(1, dom_html)["fields"]


def test_html_required_attribute_detected():
    result = _fields('<input id="email" name="email" type="email" required>')
    assert result[0]["requirement_status"] == "required"
    assert result[0]["field_type"] == "email"


def test_asterisk_in_label_for_detected_as_required():
    html = '<label for="name-field">Full name *</label><input id="name-field" name="name" type="text">'
    result = _fields(html)
    assert result[0]["requirement_status"] == "required"


def test_required_word_in_wrapping_label_detected():
    html = '<label>Phone (required) <input name="phone" type="tel"></label>'
    result = _fields(html)
    assert result[0]["requirement_status"] == "required"
    assert result[0]["field_type"] == "phone"


def test_optional_word_in_label_detected():
    html = '<label for="notes">Notes (optional)</label><input id="notes" name="notes" type="text">'
    result = _fields(html)
    assert result[0]["requirement_status"] == "optional"


def test_no_cue_anywhere_is_unsure_not_invented():
    html = '<label for="f">Favorite color</label><input id="f" name="color" type="text">'
    result = _fields(html)
    assert result[0]["requirement_status"] == "unsure"


def test_preceding_text_sibling_used_when_no_label_element():
    html = '<div>Email: <input name="email" type="email" required></div>'
    result = _fields(html)
    assert len(result) == 1


def test_submit_and_button_inputs_are_not_fields():
    html = '<input type="submit" value="Go"><input type="button" value="Next"><input name="q" type="text">'
    result = _fields(html)
    assert len(result) == 1
    assert result[0]["field_name"] == "q"


def test_select_and_textarea_are_fields():
    html = '<select name="state"><option>CA</option></select><textarea name="notes"></textarea>'
    result = _fields(html)
    types = {f["field_name"]: f["field_type"] for f in result}
    assert types == {"state": "select", "notes": "textarea"}


def test_unrecognized_input_type_is_other():
    result = _fields('<input name="color_picker" type="color">')
    assert result[0]["field_type"] == "other"


def test_field_name_falls_back_to_id_then_placeholder():
    result = _fields('<input id="my-id" type="text">')
    assert result[0]["field_name"] == "my-id"
    result2 = _fields('<input type="text" placeholder="Zip code">')
    assert result2[0]["field_name"] == "Zip code"


def test_recorder_overlay_note_input_is_never_counted_as_a_form_field():
    # recorder/overlay.py injects a real <input id="__dpa_note_input__">
    # into every captured step's DOM -- must never be picked up as a site
    # form field (see signals/dom_text.py's module docstring for the
    # class of bug this guards against).
    html = (
        '<div id="__dpa_overlay__"><input id="__dpa_note_input__" type="text" '
        'placeholder="note... (Enter to save)"></div>'
        '<input name="real_field" type="text">'
    )
    result = _fields(html)
    assert len(result) == 1
    assert result[0]["field_name"] == "real_field"


# -- account_required -------------------------------------------------------


def test_account_required_detected_from_phrase():
    result = compute_form_fields(1, "<p>Create your account to continue</p>")
    assert result["account_required"] is True


def test_account_required_detected_from_password_field():
    result = compute_form_fields(1, '<input name="pwd" type="password">')
    assert result["account_required"] is True


def test_account_required_false_when_absent():
    result = compute_form_fields(1, "<p>Submit your request as a guest</p>")
    assert result["account_required"] is False


# -- verification_demand_phrases ---------------------------------------------


def test_verification_demand_phrase_detected():
    result = compute_form_fields(1, "<p>Please upload a picture of your driver's license.</p>")
    assert "driver's license" in result["verification_demand_phrases"]


def test_no_verification_demand_phrases_is_empty_list():
    result = compute_form_fields(1, "<p>Enter your name and email.</p>")
    assert result["verification_demand_phrases"] == []


def test_empty_dom_produces_empty_fields_not_an_error():
    result = compute_form_fields(5, "")
    assert result == {"step_id": 5, "fields": [], "account_required": False, "verification_demand_phrases": []}
