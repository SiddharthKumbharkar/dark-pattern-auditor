"""recorder/pdf_capture.py -- see PLAN_PETS_COMPARISON.md section 11's
follow-up (vrtcal.com's 4 policy PDFs, including
subject-access-request-policy.pdf, are the real-world case). Test PDFs
are generated at test time via PyMuPDF itself (the same library this
module uses for rendering) -- no binary fixture committed, fully
self-contained and offline.
"""

import fitz

from recorder.masking.dom_masker import mask_dom_html
from recorder.pdf_capture import build_pdf_pseudo_html, extract_pdf, is_pdf_content_type
from signals.dom_text import parse_masked_dom


def _make_pdf_bytes(pages_text, link=None):
    doc = fitz.open()
    for text in pages_text:
        page = doc.new_page()
        y = 72
        for line in text.split("\n"):
            page.insert_text((72, y), line)
            y += 20
        if link:
            rect = fitz.Rect(72, 150, 250, 165)
            page.insert_text((72, 158), link["text"])
            page.insert_link({"kind": fitz.LINK_URI, "from": rect, "uri": link["uri"]})
    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes


# -- is_pdf_content_type --------------------------------------------------


def test_recognizes_application_pdf():
    assert is_pdf_content_type("application/pdf") is True


def test_recognizes_application_pdf_with_charset():
    assert is_pdf_content_type("application/pdf; charset=binary") is True


def test_rejects_html_content_type():
    assert is_pdf_content_type("text/html; charset=utf-8") is False


def test_rejects_none():
    assert is_pdf_content_type(None) is False


# -- extract_pdf: text + links + images -----------------------------------


def test_extracts_text_per_page():
    pdf_bytes = _make_pdf_bytes(["Page one text", "Page two text"])
    capture = extract_pdf(pdf_bytes)
    assert capture.error is None
    assert len(capture.page_texts) == 2
    assert "Page one text" in capture.page_texts[0]
    assert "Page two text" in capture.page_texts[1]


def test_extracts_clickable_link_annotation():
    pdf_bytes = _make_pdf_bytes(["Contact us"], link={"text": "Click here", "uri": "https://example.com/contact"})
    capture = extract_pdf(pdf_bytes)
    assert capture.page_links[0] == [{"uri": "https://example.com/contact"}]


def test_page_with_no_link_annotation_has_empty_links_list():
    pdf_bytes = _make_pdf_bytes(["No links here"])
    capture = extract_pdf(pdf_bytes)
    assert capture.page_links[0] == []


def test_renders_a_page_image_per_page():
    pdf_bytes = _make_pdf_bytes(["One", "Two", "Three"])
    capture = extract_pdf(pdf_bytes)
    assert len(capture.page_images_png) == 3
    assert all(img is not None and len(img) > 0 for img in capture.page_images_png)


def test_malformed_pdf_bytes_never_raises():
    capture = extract_pdf(b"not a real pdf at all")
    assert capture.error is not None
    assert capture.page_texts == []
    assert capture.page_images_png == []


# -- build_pdf_pseudo_html: the DOM-equivalent artifact --------------------


def test_one_div_per_page_with_data_page_attribute():
    pdf_bytes = _make_pdf_bytes(["Page A", "Page B"])
    pseudo_html = build_pdf_pseudo_html(extract_pdf(pdf_bytes))
    assert 'data-page="1"' in pseudo_html
    assert 'data-page="2"' in pseudo_html


def test_clickable_link_becomes_a_real_anchor_tag():
    pdf_bytes = _make_pdf_bytes(["x"], link={"text": "Click here", "uri": "https://example.com/real-link"})
    pseudo_html = build_pdf_pseudo_html(extract_pdf(pdf_bytes))
    soup = parse_masked_dom(pseudo_html)
    anchors = soup.find_all("a")
    assert any(a.get("href") == "https://example.com/real-link" for a in anchors)


def test_plaintext_url_mention_is_not_wrapped_in_an_anchor_tag():
    # The core "non-clickable links recorded as such" ask -- a URL that
    # merely appears in the PDF's own TEXT (no link annotation at all)
    # must stay plain text, never promoted to a real <a> -- the absence
    # of a link IS the Hidden-Information evidence.
    pdf_bytes = _make_pdf_bytes(["Visit https://example.com/plain-mention for info"])
    pseudo_html = build_pdf_pseudo_html(extract_pdf(pdf_bytes))
    soup = parse_masked_dom(pseudo_html)
    assert soup.find_all("a") == []
    marker = soup.find(attrs={"data-pdf-plaintext-url": "true"})
    assert marker is not None
    assert marker.get_text() == "https://example.com/plain-mention"


def test_clickable_pdf_link_is_findable_as_a_normal_anchor_by_bs4_signals():
    # Proof this integrates with existing BeautifulSoup-based signals
    # (e.g. signals/link_affordance.py's own soup.find_all("a", ...)
    # convention) with zero changes on their end -- a real PDF link is
    # just a normal <a href> tag in the stored pseudo-HTML, findable the
    # exact same way a real HTML page's link already is. (link_affordance.py
    # itself additionally needs computed-style data from evidence_probe.py,
    # which has no live-page equivalent for PDF content -- out of scope
    # here; this only confirms the <a> tag itself is real/findable.)
    pdf_bytes = _make_pdf_bytes(["x"], link={"text": "Click here", "uri": "https://example.com/real-link"})
    pseudo_html = build_pdf_pseudo_html(extract_pdf(pdf_bytes))
    soup = parse_masked_dom(pseudo_html)
    assert len(soup.find_all("a", href=True)) == 1


# -- masking: PII inside PDF text must still be caught ---------------------


def test_email_in_pdf_text_is_masked_like_any_other_dom_text():
    pdf_bytes = _make_pdf_bytes(["Contact jane.doe@example.com for your request."])
    pseudo_html = build_pdf_pseudo_html(extract_pdf(pdf_bytes))
    result = mask_dom_html(pseudo_html, form_fields=[], salt="test-salt")
    assert "jane.doe@example.com" not in result.masked_html
    assert "email" in result.redaction_kinds


def test_pdf_with_no_pii_has_no_redactions():
    pdf_bytes = _make_pdf_bytes(["This page has no personal data at all."])
    pseudo_html = build_pdf_pseudo_html(extract_pdf(pdf_bytes))
    result = mask_dom_html(pseudo_html, form_fields=[], salt="test-salt")
    assert result.redaction_kinds == []
