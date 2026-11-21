"""recorder/dom.py::extract_dom() -- shadow-aware serialization. See
PLAN_PETS_COMPARISON.md section 11's follow-up (zs.com's
zs.bigidprivacy.cloud/consumer form is the real-world case this fixes).
Real headless Playwright, a real open shadow root attached via
attachShadow({mode: 'open'}) -- not a mock, since the whole point is
whether the real browser's own shadow-DOM semantics are handled.
"""

import pytest
from playwright.sync_api import sync_playwright

from recorder.dom import extract_dom
from signals.forms import compute_form_fields

HOST_PAGE_HTML = "<!DOCTYPE html><html><body><div id='app'></div></body></html>"

_ATTACH_SHADOW_FORM_JS = """
() => {
  const host = document.createElement('div');
  host.id = 'shadow-host';
  const root = host.attachShadow({ mode: 'open' });
  root.innerHTML = `
    <form>
      <label for="email-field">Email</label>
      <input id="email-field" name="email" type="email" required>
      <button type="submit">Submit request</button>
    </form>
  `;
  document.getElementById('app').appendChild(host);
}
"""


@pytest.fixture
def page():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        pg = browser.new_page()
        pg.set_content(HOST_PAGE_HTML)
        pg.evaluate(_ATTACH_SHADOW_FORM_JS)
        yield pg
        browser.close()


def test_plain_page_content_cannot_see_shadow_dom_at_all(page):
    # The "before" half of "fields found before vs after" -- documents
    # the real gap this fix closes, not just asserts the fix itself.
    assert "email-field" not in page.content()


def test_extract_dom_inlines_the_open_shadow_root(page):
    masked = extract_dom(page)
    assert "email-field" in masked
    assert 'data-dpa-shadow-root="true"' in masked
    assert "<template" in masked


def test_extract_dom_preserves_light_dom_structure(page):
    masked = extract_dom(page)
    assert '<div id="shadow-host">' in masked or "shadow-host" in masked


def test_forms_py_sees_the_shadow_nested_field_after_the_fix(page):
    # The "after" half -- compute_form_fields() (Layer 3, pure) reading
    # page.content()'s own old output finds nothing; reading
    # extract_dom()'s new output finds the real field. Same function,
    # same input SHAPE (a DOM HTML string) -- only the capture side
    # changed.
    before = compute_form_fields(1, page.content())
    after = compute_form_fields(1, extract_dom(page))

    assert before["fields"] == []
    assert len(after["fields"]) == 1
    assert after["fields"][0]["field_type"] == "email"


def test_shadow_dom_extraction_never_mutates_the_live_page(page):
    before_content = page.content()
    extract_dom(page)
    after_content = page.content()
    assert before_content == after_content


def test_text_inside_shadow_root_is_still_maskable(page):
    from recorder.masking.dom_masker import mask_dom_html

    # A real email mention inside shadow-DOM TEXT (not a form value) --
    # confirms the existing text-node masking pass (pure BeautifulSoup,
    # agnostic to shadow-vs-not) still catches PII once it's inlined.
    page.evaluate(
        "() => { document.getElementById('shadow-host').shadowRoot.innerHTML += "
        "'<p id=\\'contact\\'>Contact jane.doe@example.com for help.</p>'; }"
    )
    masked_html = extract_dom(page)
    result = mask_dom_html(masked_html, form_fields=[], salt="test-salt")
    assert "jane.doe@example.com" not in result.masked_html
    assert "email" in result.redaction_kinds


def test_no_shadow_root_falls_back_to_plain_content_shape():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        pg = browser.new_page()
        pg.set_content("<!DOCTYPE html><html><body><p>plain page</p></body></html>")
        masked = extract_dom(pg)
        assert "plain page" in masked
        assert "data-dpa-shadow-root" not in masked
        browser.close()
