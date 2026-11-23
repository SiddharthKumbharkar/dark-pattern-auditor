from signals.forms import compute_form_fields


def _fields(dom_html):
    return compute_form_fields(1, dom_html)["fields"]


def test_html_required_attribute_detected():
    result = _fields('<input id="email" name="email" type="email" required>')
    assert result[0]["requirement_status"] == "required"
    assert result[0]["field_type"] == "email"


def test_aria_required_true_detected_as_required():
    result = _fields('<input id="email" name="email" type="email" aria-required="true">')
    assert result[0]["requirement_status"] == "required"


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


# -- flow scoping: marketing forms / anti-spam fields excluded --------------


def test_anti_spam_fields_excluded_from_fields_list():
    html = '<input name="g-recaptcha-response" type="textarea"><input name="hs_context" type="hidden"><input name="real" type="text">'
    result = _fields(html)
    assert [f["field_name"] for f in result] == ["real"]


def test_marketing_form_fields_excluded_real_tunnldata_shape():
    html = """
    <form id="hs_form_target_footer_cta_">
      <input name="firstname" required>
      <input name="lastname" required>
      <input name="email" required>
      <input name="company" required>
      <input type="checkbox" name="subscribe_to_tunnl_product_updates_2">
    </form>
    """
    assert _fields(html) == []


def test_real_request_form_fields_kept_even_with_an_excluded_marketing_form_on_the_same_page():
    # End-to-end shape of the real tunnldata.com fix: the homepage's
    # marketing form is excluded, the real DSAR request form's own 7
    # required fields are kept in full.
    html = """
    <form id="hs_form_target_footer_cta_">
      <input name="firstname" required>
      <input type="checkbox" name="subscribe_to_newsletter">
    </form>
    <form id="dsar-request-form">
      <input aria-required="true" name="email" type="email">
      <input aria-required="true" name="first_name" type="text">
      <input aria-required="true" name="last_name" type="text">
      <input aria-required="true" name="addr1" type="text">
      <input aria-required="true" name="city" type="text">
      <input aria-required="true" name="state" type="text">
      <input aria-required="true" name="zip" type="text">
      <input name="addr2" type="text">
      <input name="phone_num" type="text">
    </form>
    """
    result = _fields(html)
    required_names = {f["field_name"] for f in result if f["requirement_status"] == "required"}
    assert required_names == {"email", "first_name", "last_name", "addr1", "city", "state", "zip"}
    assert len(required_names) == 7


# -- account_required -------------------------------------------------------


def test_account_required_detected_from_phrase():
    # Demand-context word ("submit") now required in the same sentence
    # -- see the module-level false-positive writeup above
    # _VERIFICATION_DEMAND_PHRASES. A bare "create your account to
    # continue" with no request/submission context at all is no longer
    # enough on its own (see
    # test_account_required_not_detected_without_demand_context below).
    result = compute_form_fields(1, "<p>Create your account to submit your request.</p>")
    assert result["account_required"] is True


def test_account_required_not_detected_without_demand_context():
    result = compute_form_fields(1, "<p>Create your account to continue.</p>")
    assert result["account_required"] is False


def test_account_required_not_detected_when_negated_real_zs_com_sentence():
    # Real false positive from zs.com's own privacy notice: "create a
    # profile" matched inside a sentence that explicitly NEGATES it.
    html = (
        "<p>We use technologies that collect data about the use of our Web site "
        "which do not identify you directly. We do not use IP addresses to identify "
        "you or to create a profile about you.</p>"
    )
    result = compute_form_fields(1, html)
    assert result["account_required"] is False


def test_account_required_not_detected_when_conditional_real_tunnldata_sentence():
    # Real false positive from tunnldata.com's own privacy policy: a
    # CONDITIONAL "if you sign up..." describing an optional marketing
    # account, not a requirement of the request flow.
    html = (
        "<p>If you sign up for a Tunnl account, you will provide us with your "
        "email address, name, company name, and you will create a password.</p>"
    )
    result = compute_form_fields(1, html)
    assert result["account_required"] is False


def test_account_required_not_detected_in_a_data_category_list_real_tunnldata_sentence():
    # Real false positive from tunnldata.com's own CCPA "purposes of
    # collection" disclosure list -- "Create an Account" as one bullet
    # among several, not an instruction to the reader.
    html = (
        "<p>We will collect the following personal data that you voluntarily "
        "provide to us for the following purposes: Create an Account. Respond to "
        "customer service requests.</p>"
    )
    result = compute_form_fields(1, html)
    assert result["account_required"] is False


def test_account_required_detected_from_password_field():
    result = compute_form_fields(1, '<input name="pwd" type="password">')
    assert result["account_required"] is True


def test_account_required_false_when_absent():
    result = compute_form_fields(1, "<p>Submit your request as a guest</p>")
    assert result["account_required"] is False


# -- verification_demand_phrases ---------------------------------------------


def test_verification_demand_phrase_detected():
    # Demand-context word ("verify") now required in the same sentence
    # -- see test_verification_demand_phrase_not_detected_without_demand_context
    # below for the bare-mention case this is meant to exclude.
    result = compute_form_fields(1, "<p>To verify your request, please upload a picture of your driver's license.</p>")
    assert "driver's license" in result["verification_demand_phrases"]


def test_no_verification_demand_phrases_is_empty_list():
    result = compute_form_fields(1, "<p>Enter your name and email.</p>")
    assert result["verification_demand_phrases"] == []


def test_verification_demand_phrase_not_detected_without_demand_context():
    result = compute_form_fields(1, "<p>Please upload a picture of your driver's license.</p>")
    assert result["verification_demand_phrases"] == []


def test_verification_demand_phrase_not_detected_in_a_data_category_list_real_zs_com_sentence_1():
    # Real false positive from zs.com's own privacy notice: a GDPR-style
    # sensitive-data-category disclosure, explicitly asking the reader
    # NOT to submit this data -- not a verification demand at all.
    html = (
        "<p>We generally do not collect personal data relating to ethnic origin or race, "
        "marital status, political opinions or affiliations, ideological views or activities, "
        "trade union membership, religious beliefs, physical or mental health, genetic or "
        "biometric information, sexual orientation, information on social security measures, "
        "or administrative or criminal proceedings or records. We therefore suggest that you do "
        "not provide sensitive personal data of this type to us through our Web site.</p>"
    )
    result = compute_form_fields(1, html)
    assert result["verification_demand_phrases"] == []


def test_verification_demand_phrase_not_detected_in_a_data_category_list_real_zs_com_sentence_2():
    # Real false positive from zs.com's own California privacy notice:
    # a standard CCPA "categories of personal information we collect"
    # disclosure list.
    html = (
        "<p>Protected classification characteristics under California or federal law. "
        "Commercial information, including records of products or services purchased. "
        "Biometric information. Internet or other similar network activity, including "
        "interaction with an Internet Website, application, or advertisement.</p>"
    )
    result = compute_form_fields(1, html)
    assert result["verification_demand_phrases"] == []


def test_verification_demand_phrase_still_detected_when_genuinely_demanded():
    html = (
        "<p>In order to process your request, we require you to submit a government-issued ID "
        "to verify your identity.</p>"
    )
    result = compute_form_fields(1, html)
    assert "government-issued id" in result["verification_demand_phrases"]


def test_empty_dom_produces_empty_fields_not_an_error():
    result = compute_form_fields(5, "")
    assert result == {"step_id": 5, "fields": [], "account_required": False, "verification_demand_phrases": []}
