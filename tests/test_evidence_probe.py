"""Tests for recorder/evidence_probe.py -- the only recorder code that
captures computed CSS/geometry for interactive elements. Real headless
Playwright, no mocks: this is a single page.evaluate() call, trivial
enough in isolation that a fake Page object would just be re-testing the
fake, not the real extraction.
"""

import pytest
from playwright.sync_api import sync_playwright

from recorder.evidence_probe import capture_interactive_elements

PAGE_HTML = """<!DOCTYPE html>
<html><body>
<button id="text-btn">Cancel my plan</button>
<button id="icon-close" aria-label="Close"><svg></svg></button>
<button id="no-label"><svg></svg></button>
<a id="text-and-aria" aria-label="Close this dialog">×</a>
<a id="underlined-link" href="#" style="text-decoration: underline;">Privacy Rights Request</a>
<a id="disguised-link" href="#" style="text-decoration: none; color: inherit;">Privacy Rights Request</a>
</body></html>
"""


@pytest.fixture
def page():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        pg = browser.new_page()
        pg.set_content(PAGE_HTML)
        yield pg
        browser.close()


def _by_selector(elements, selector):
    return next(el for el in elements if el["selector"] == selector)


def test_text_button_has_its_own_text_and_no_aria_label(page):
    elements = capture_interactive_elements(page)
    el = _by_selector(elements, "#text-btn")
    assert el["text"] == "Cancel my plan"
    assert el["aria_label"] == ""


def test_icon_only_button_has_empty_text_but_captures_aria_label(page):
    elements = capture_interactive_elements(page)
    el = _by_selector(elements, "#icon-close")
    assert el["text"] == ""
    assert el["aria_label"] == "Close"


def test_icon_only_button_with_no_aria_label_has_both_empty(page):
    elements = capture_interactive_elements(page)
    el = _by_selector(elements, "#no-label")
    assert el["text"] == ""
    assert el["aria_label"] == ""


def test_element_with_both_text_and_aria_label_captures_both_independently(page):
    # signals/stated_vs_actual.py decides which one to prefer -- this
    # layer just reports what's actually on the element, unfiltered.
    elements = capture_interactive_elements(page)
    el = _by_selector(elements, "#text-and-aria")
    assert el["text"] == "×"
    assert el["aria_label"] == "Close this dialog"


# -- text_decoration_line: feeds the planned signals/link_affordance.py ----


def test_underlined_link_reports_underline(page):
    elements = capture_interactive_elements(page)
    el = _by_selector(elements, "#underlined-link")
    assert el["text_decoration_line"] == "underline"


def test_disguised_link_with_no_underline_reports_none(page):
    elements = capture_interactive_elements(page)
    el = _by_selector(elements, "#disguised-link")
    assert el["text_decoration_line"] == "none"


def test_button_without_explicit_decoration_still_reports_a_value(page):
    # text_decoration_line is captured for every interactive element, not
    # just <a> tags (see the module docstring) -- a plain button's own
    # (browser-default "none") value must still come back as a string,
    # never missing/null.
    elements = capture_interactive_elements(page)
    el = _by_selector(elements, "#text-btn")
    assert el["text_decoration_line"] == "none"


# -- shadow DOM piercing: PLAN_PETS_COMPARISON.md section 11's follow-up --
# (zs.com's zs.bigidprivacy.cloud/consumer form is the real-world case.)
# document.querySelectorAll never looks inside a shadow root on its own;
# capture_interactive_elements() must still find a button/link nested in
# one, or signals/visual_asymmetry.py-type consumers would simply never
# see it.


@pytest.fixture
def shadow_page():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        pg = browser.new_page()
        pg.set_content("<!DOCTYPE html><html><body><div id='app'></div></body></html>")
        pg.evaluate("""
            () => {
                const host = document.createElement('div');
                host.id = 'shadow-host';
                const root = host.attachShadow({ mode: 'open' });
                root.innerHTML = '<button id="shadow-btn">Opt out</button>';
                document.getElementById('app').appendChild(host);
            }
        """)
        yield pg
        browser.close()


def test_plain_queryselectorall_cannot_see_into_an_open_shadow_root(shadow_page):
    found = shadow_page.evaluate("() => document.querySelectorAll('button').length")
    assert found == 0  # documents the real gap this fix closes


def test_capture_interactive_elements_finds_a_shadow_nested_button(shadow_page):
    elements = capture_interactive_elements(shadow_page)
    texts = [el["text"] for el in elements]
    assert "Opt out" in texts


def test_shadow_nested_element_selector_marks_the_shadow_boundary(shadow_page):
    elements = capture_interactive_elements(shadow_page)
    el = next(e for e in elements if e["text"] == "Opt out")
    assert ">>>" in el["selector"]


def test_non_shadow_elements_are_unaffected_by_the_shadow_piercing_walk(page):
    # Regression check against the OTHER fixture in this file (no shadow
    # DOM at all) -- the rewritten cssSelector()/queryAllDeep() must not
    # change behavior for the common, non-shadow case.
    elements = capture_interactive_elements(page)
    el = _by_selector(elements, "#text-btn")
    assert ">>>" not in el["selector"]
