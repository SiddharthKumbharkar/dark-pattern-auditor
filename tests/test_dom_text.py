"""Tests for signals/dom_text.py -- the shared per-element text/structure
extraction multiple evidence signals (claims, price_drift, complexity,
path_deviation, friction) build on.
"""

from signals.dom_text import (
    extract_text_candidates,
    full_text,
    full_text_excluding_landmarks,
    has_interstitial,
    has_no_interactive_elements,
    has_retention_offer,
    required_field_count,
)


# -- extract_text_candidates -----------------------------------------------


def test_extract_text_candidates_returns_own_text_with_a_selector():
    html = '<div id="promo">Only 2 left in stock</div>'
    candidates = extract_text_candidates(html)
    assert len(candidates) == 1
    assert candidates[0]["text"] == "Only 2 left in stock"
    assert candidates[0]["selector"] == "#promo"


def test_extract_text_candidates_skips_script_and_style_content():
    html = "<html><head><style>.x{color:red}</style></head><body><script>var x=1;</script><p>Real text</p></body></html>"
    candidates = extract_text_candidates(html)
    texts = [c["text"] for c in candidates]
    assert "Real text" in texts
    assert not any("color:red" in t or "var x" in t for t in texts)


def test_extract_text_candidates_skips_whitespace_only_nodes():
    html = "<div>   \n  </div><p>Actual content</p>"
    candidates = extract_text_candidates(html)
    assert [c["text"] for c in candidates] == ["Actual content"]


def test_extract_text_candidates_does_not_concatenate_descendant_text():
    # Each text node's OWN text only -- not a merged parent+child blob.
    html = "<div>Parent text<span>Child text</span></div>"
    candidates = extract_text_candidates(html)
    texts = sorted(c["text"] for c in candidates)
    assert texts == ["Child text", "Parent text"]


def test_extract_text_candidates_selector_uses_id_when_present():
    html = '<div><p id="unique">Hello</p></div>'
    candidates = extract_text_candidates(html)
    assert candidates[0]["selector"] == "#unique"


def test_extract_text_candidates_selector_disambiguates_siblings_by_nth_of_type():
    html = "<div><p>First</p><p>Second</p></div>"
    candidates = extract_text_candidates(html)
    selectors = {c["text"]: c["selector"] for c in candidates}
    assert selectors["First"] != selectors["Second"]


def test_extract_text_candidates_empty_html_returns_empty_list():
    assert extract_text_candidates("") == []
    assert extract_text_candidates(None) == []


# -- full_text ------------------------------------------------------------


def test_full_text_joins_visible_text_with_spaces():
    html = "<div><h1>Title</h1><p>Body text</p></div>"
    text = full_text(html)
    assert "Title" in text
    assert "Body text" in text


def test_full_text_empty_html_returns_empty_string():
    assert full_text("") == ""
    assert full_text(None) == ""


# -- full_text_excluding_landmarks -------------------------------------------


def test_full_text_excluding_landmarks_drops_nav_header_footer_tags():
    html = (
        "<header>Site Header</header>"
        "<nav>Home About Contact</nav>"
        "<main><p>The real article body text.</p></main>"
        "<footer>Copyright 2026</footer>"
    )
    text = full_text_excluding_landmarks(html)
    assert "The real article body text." in text
    assert "Site Header" not in text
    assert "Home About Contact" not in text
    assert "Copyright 2026" not in text


def test_full_text_excluding_landmarks_drops_role_navigation_and_menu():
    html = (
        '<div role="navigation">Solutions Technology Resources Company</div>'
        '<div role="menu">Publisher Monetization Programmatic Demand</div>'
        "<main><p>The real article body text.</p></main>"
    )
    text = full_text_excluding_landmarks(html)
    assert "The real article body text." in text
    assert "Solutions Technology Resources Company" not in text
    assert "Publisher Monetization Programmatic Demand" not in text


def test_full_text_excluding_landmarks_keeps_full_text_unchanged():
    # full_text() itself must NOT be affected -- other callers (e.g.
    # has_retention_offer, a footer cookie-settings link) may
    # legitimately need nav/footer content.
    html = "<nav>Cookie Settings</nav><main><p>Body</p></main>"
    assert "Cookie Settings" in full_text(html)
    assert "Cookie Settings" not in full_text_excluding_landmarks(html)


def test_full_text_excluding_landmarks_real_vrtcal_contact_us_shape():
    # Real case: vrtcal.com's own contact-us.php scored a 23.4 reading
    # grade almost entirely driven by its own nav menu's punctuation-free
    # labels. This reproduces that shape closely enough to confirm the
    # fix actually lowers the grade, without needing the live page.
    import sys

    sys.path.insert(0, ".")
    from signals.complexity import flesch_kincaid_grade

    nav_html = (
        "<nav>"
        "Solutions Publisher Monetization 0-hop maximum net yield for Apps, Web & CTV "
        "Programmatic Demand DSPs 100% direct clean supply & QPS curation "
        "Performance Marketing Fully Managed CPA, CPI, CPC, CPM & ROAS "
        "Technology Decisionr Machine Learning Performance & Direct Ad Server "
        "Resources Technical Documentation Publisher Reporting API, Prebid & SDK guides "
        "Company About VRTCAL Santa Barbara HQ & 100% direct mission"
        "</nav>"
    )
    real_sentence = (
        "Have questions about monetizing Apps, Sites, or CTV Channels, "
        "or launching a DSP or Performance integration? Our team is ready to help."
    )
    html = f"<html><body>{nav_html}<main><p>{real_sentence}</p></main></body></html>"

    grade_with_nav = flesch_kincaid_grade(full_text(html))
    grade_without_nav = flesch_kincaid_grade(full_text_excluding_landmarks(html))
    assert grade_with_nav is not None and grade_without_nav is not None
    assert grade_without_nav < grade_with_nav


# -- required_field_count --------------------------------------------------


def test_required_field_count_counts_required_inputs():
    html = '<form><input required><input><select required></select><textarea required></textarea></form>'
    assert required_field_count(html) == 3


def test_required_field_count_zero_when_no_required_fields():
    html = "<form><input><input></form>"
    assert required_field_count(html) == 0


def test_required_field_count_empty_html():
    assert required_field_count("") == 0


def test_required_field_count_recognizes_aria_required():
    # Real detection gap: tunnldata.com's own real request form marks
    # requirements via aria-required="true" only, never the literal
    # `required` attribute -- used to read as 0 required fields.
    html = '<form><input aria-required="true" name="first_name"><input name="middle_name"></form>'
    assert required_field_count(html) == 1


def test_required_field_count_excludes_anti_spam_fields():
    html = '<form><input required name="recaptcha-token"><input required name="hs_context"></form>'
    assert required_field_count(html) == 0


def test_required_field_count_excludes_a_marketing_form_real_tunnldata_shape():
    # Real case: tunnldata.com's own homepage footer newsletter CTA --
    # required name/email/company fields that are otherwise
    # indistinguishable from a real request form's own fields, scoped
    # out ONLY because the form also contains a "subscribe" field.
    html = """
    <form id="hs_form_target_footer_cta_">
      <input required name="firstname">
      <input required name="lastname">
      <input required name="email">
      <input required name="company">
      <input type="checkbox" name="subscribe_to_tunnl_product_updates_2">
    </form>
    """
    assert required_field_count(html) == 0


def test_required_field_count_counts_the_real_request_form_alongside_an_excluded_marketing_form():
    html = """
    <form id="hs_form_target_footer_cta_">
      <input required name="firstname">
      <input type="checkbox" name="subscribe_to_newsletter">
    </form>
    <form id="dsar-request-form">
      <input aria-required="true" name="first_name">
      <input aria-required="true" name="last_name">
      <input aria-required="true" name="email">
    </form>
    """
    assert required_field_count(html) == 3


# -- has_interstitial -------------------------------------------------------


def test_has_interstitial_detects_role_dialog():
    assert has_interstitial('<div role="dialog">Are you sure?</div>') is True


def test_has_interstitial_detects_keyword_in_class():
    assert has_interstitial('<div class="newsletter-popup">Subscribe</div>') is True
    assert has_interstitial('<div class="confirm-modal">Confirm?</div>') is True
    assert has_interstitial('<div class="overlay-backdrop"></div>') is True


def test_has_interstitial_detects_keyword_in_id():
    assert has_interstitial('<div id="cancel-confirm-dialog">Wait</div>') is True


def test_has_interstitial_false_for_ordinary_content():
    assert has_interstitial("<div class='product-card'>Item</div>") is False


def test_has_interstitial_empty_html():
    assert has_interstitial("") is False


# -- has_no_interactive_elements --------------------------------------------


def test_has_no_interactive_elements_true_for_dead_end_page():
    assert has_no_interactive_elements("<div><p>Nothing to click.</p></div>") is True


def test_has_no_interactive_elements_false_when_button_present():
    assert has_no_interactive_elements("<div><button>Continue</button></div>") is False


def test_has_no_interactive_elements_false_when_link_present():
    assert has_no_interactive_elements('<div><a href="/next">Next</a></div>') is False


def test_has_no_interactive_elements_false_when_role_button_present():
    assert has_no_interactive_elements('<div><span role="button">Go</span></div>') is False


def test_has_no_interactive_elements_empty_html_is_true():
    assert has_no_interactive_elements("") is True


# -- has_retention_offer -----------------------------------------------------


def test_has_retention_offer_detects_before_you_go():
    assert has_retention_offer("<div>Wait! Before you go, here's an offer.</div>") is True


def test_has_retention_offer_detects_percent_off():
    assert has_retention_offer("<p>Get 50% off your next order.</p>") is True


def test_has_retention_offer_detects_dont_leave_variants():
    assert has_retention_offer("<p>Don't leave just yet.</p>") is True
    assert has_retention_offer("<p>We'd hate to see you go.</p>") is True
    assert has_retention_offer("<p>Stay with us and save.</p>") is True


def test_has_retention_offer_false_for_ordinary_copy():
    assert has_retention_offer("<p>Free shipping on all orders.</p>") is False


def test_has_retention_offer_empty_html():
    assert has_retention_offer("") is False


# -- recorder overlay exclusion (_parse_dom) ---------------------------------
#
# The recorder's own injected control panel (recorder/overlay.py,
# id="__dpa_overlay__") is real DOM present on EVERY captured step of
# EVERY episode -- confirmed via journey/ground_truth.py's
# validate-against-truth notes on a real recorded episode. Left in, it
# silently breaks every structure/text-based signal in this module.

_OVERLAY_HTML = (
    '<div id="__dpa_overlay__" class="dpa-recording-overlay">'
    '<p>Goal: cancel your membership</p>'
    '<button data-dpa-btn="achieved">Mark goal achieved</button>'
    '<button data-dpa-btn="end">End session</button>'
    "</div>"
)


def test_has_interstitial_ignores_the_recorder_overlay():
    # The overlay's own id literally contains "overlay", one of
    # _INTERSTITIAL_KEYWORDS -- without exclusion this is always True.
    assert has_interstitial(_OVERLAY_HTML) is False


def test_has_interstitial_still_detects_a_real_interstitial_alongside_the_overlay():
    html = _OVERLAY_HTML + '<div role="dialog">Are you sure?</div>'
    assert has_interstitial(html) is True


def test_has_no_interactive_elements_ignores_the_recorder_overlays_own_buttons():
    # The overlay contains real <button> elements -- without exclusion a
    # genuinely dead page (zero real interactive elements) never reads as
    # a dead end, because the overlay's buttons always match.
    html = _OVERLAY_HTML + "<p>Nothing else to click.</p>"
    assert has_no_interactive_elements(html) is True


def test_has_no_interactive_elements_still_detects_a_real_button_alongside_the_overlay():
    html = _OVERLAY_HTML + "<button>Continue</button>"
    assert has_no_interactive_elements(html) is False


def test_extract_text_candidates_excludes_the_overlays_own_text():
    html = _OVERLAY_HTML + "<p>Real page content</p>"
    texts = [c["text"] for c in extract_text_candidates(html)]
    assert texts == ["Real page content"]
    assert not any("Mark goal achieved" in t or "End session" in t for t in texts)


def test_full_text_excludes_the_overlays_own_text():
    html = _OVERLAY_HTML + "<p>Real page content</p>"
    text = full_text(html)
    assert "Real page content" in text
    assert "Mark goal achieved" not in text
    assert "End session" not in text


def test_has_retention_offer_ignores_overlay_text_but_still_detects_real_copy():
    html = _OVERLAY_HTML + "<p>Wait! Before you go, here's an offer.</p>"
    assert has_retention_offer(html) is True
    # and the negative case: overlay alone, no real retention copy
    assert has_retention_offer(_OVERLAY_HTML) is False


def test_required_field_count_unaffected_by_overlay_presence():
    html = _OVERLAY_HTML + "<form><input required></form>"
    assert required_field_count(html) == 1
