"""PDF capture for recorder/replay.py (Layer 1) -- see
PLAN_PETS_COMPARISON.md section 11's follow-up. vrtcal.com's 4 policy
PDFs (including subject-access-request-policy.pdf) are the real-world
case: a replayed trajectory can navigate straight to a PDF instead of an
HTML page, and the existing capture path (extract_dom/capture_screenshot,
both Playwright-page-based) has nothing meaningful to do with one --
page.content() on a PDF-viewer tab returns Chromium's OWN viewer UI
markup, not the document's actual text.

Wraps extracted PDF text into a small synthetic HTML document (one
<div class="pdf-page"> per page) -- deliberately NOT a new, separate
artifact type: every existing BeautifulSoup-based consumer
(signals/forms.py, signals/dom_text.py, signals/claims.py,
signals/link_affordance.py, recorder/masking/dom_masker.py) reads this
exactly like any other stored DOM snapshot, with zero changes on their
end. A clickable link annotation becomes a real <a href> tag (so a
link-affordance-type signal sees it as an actual link); a bare URL found
in the page's own TEXT via regex is wrapped only in a
<span data-pdf-plaintext-url="true"> marker, deliberately never an <a>
tag -- the absence of a real link IS the Hidden-Information evidence a
non-clickable "link" represents (see the module's own build_pdf_pseudo_html
docstring).

Two independent extraction libraries, each used for what it's actually
good at: pypdf for text + link annotations (pure Python, no system
dependency); PyMuPDF (fitz) only for page-image rendering (pypdf itself
cannot rasterize at all).
"""

import html
import io
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import fitz
import pypdf

_PLAIN_URL_RE = re.compile(r"https?://[^\s<>\"']+")


def is_pdf_content_type(content_type: Optional[str]) -> bool:
    return bool(content_type) and "application/pdf" in content_type.lower()


@dataclass
class PdfCapture:
    page_texts: List[str] = field(default_factory=list)
    # One list per page -- [{"uri": "..."}], from real clickable link
    # annotations only (never a bare-text URL -- see module docstring).
    page_links: List[List[Dict]] = field(default_factory=list)
    # One entry per page -- raw PNG bytes, or None if that page's render
    # failed (rendering is independent per page; one bad page shouldn't
    # cost every other page its image). Empty list entirely if PyMuPDF
    # itself couldn't open the document at all.
    page_images_png: List[Optional[bytes]] = field(default_factory=list)
    error: Optional[str] = None


def extract_pdf(pdf_bytes: bytes) -> PdfCapture:
    """Never raises -- a PDF this codebase can't parse at all comes back
    as an empty PdfCapture with `error` set, same "capture what we can,
    disclose what we can't" convention every other capture path in this
    recorder already follows (see recorder/replay.py's own per-step
    try/except-per-substep style)."""
    capture = PdfCapture()
    try:
        reader = pypdf.PdfReader(io.BytesIO(pdf_bytes))
        for pdf_page in reader.pages:
            try:
                capture.page_texts.append(pdf_page.extract_text() or "")
            except Exception:
                capture.page_texts.append("")
            links: List[Dict] = []
            try:
                for annot_ref in (pdf_page.get("/Annots") or []):
                    try:
                        obj = annot_ref.get_object()
                        if obj.get("/Subtype") != "/Link":
                            continue
                        action = obj.get("/A")
                        uri = action.get("/URI") if action else None
                        if uri:
                            links.append({"uri": str(uri)})
                    except Exception:
                        continue
            except Exception:
                pass
            capture.page_links.append(links)
    except Exception as exc:
        capture.error = f"pypdf: {exc}"
        return capture

    try:
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        try:
            for i in range(len(doc)):
                try:
                    pixmap = doc[i].get_pixmap()
                    capture.page_images_png.append(pixmap.tobytes("png"))
                except Exception:
                    capture.page_images_png.append(None)
        finally:
            doc.close()
    except Exception as exc:
        capture.page_images_png = [None] * len(capture.page_texts)
        capture.error = (capture.error + "; " if capture.error else "") + f"render: {exc}"

    return capture


def build_pdf_pseudo_html(capture: PdfCapture) -> str:
    """See module docstring -- one <div class="pdf-page" data-page="N">
    per page; clickable link annotations become real <a> tags, a
    plain-text URL mention is wrapped in a non-link marker span. URL
    detection runs on the RAW (unescaped) text first so the regex's
    character offsets are correct, then each resulting piece is HTML-
    escaped independently -- escaping first and matching second would
    risk a URL's own escaped entities splitting the match."""
    body_parts = []
    for i, text in enumerate(capture.page_texts):
        pieces = []
        last_end = 0
        for match in _PLAIN_URL_RE.finditer(text):
            if match.start() > last_end:
                pieces.append(html.escape(text[last_end:match.start()]))
            pieces.append(f'<span data-pdf-plaintext-url="true">{html.escape(match.group(0))}</span>')
            last_end = match.end()
        if last_end < len(text):
            pieces.append(html.escape(text[last_end:]))
        page_html = "".join(pieces)

        links = capture.page_links[i] if i < len(capture.page_links) else []
        links_html = "".join(
            f'<a href="{html.escape(link["uri"])}">{html.escape(link["uri"])}</a>' for link in links
        )
        body_parts.append(f'<div class="pdf-page" data-page="{i + 1}">{page_html}{links_html}</div>')

    return "<!DOCTYPE html><html><body>" + "".join(body_parts) + "</body></html>"
