"""Raw DOM and visible-text extraction from a live Playwright page."""

from typing import List

from playwright.sync_api import Page

# page.content() (plain outerHTML serialization) never includes an open
# shadow root's content at all -- shadow DOM is a genuinely separate tree,
# invisible to naive serialization. This custom, non-mutating serializer
# (PLAN_PETS_COMPARISON.md section 11's follow-up -- zs.com's
# zs.bigidprivacy.cloud/consumer form is the real-world case) inlines each
# open shadow root's content as a real child node -- a
# <template data-dpa-shadow-root="true"> wrapping the shadow root's own
# children -- using the real, standardized "declarative shadow DOM"
# template syntax as the carrier, so every EXISTING BeautifulSoup-based
# consumer (forms.py, dom_text.py, claims.py, masking) sees shadow-DOM
# content with zero changes on their end: a <template> tag's children are
# just normal descendant nodes to html.parser, no shadow-DOM awareness
# needed downstream. Closed-mode shadow roots are NOT included --
# `element.shadowRoot` returns null for those from page-context JS, with
# no workaround available without CDP; scope is explicitly open-mode only,
# per the ask. Never mutates the live page -- builds a fresh string via
# recursive traversal, never clones/replaces anything in the real DOM.
_SHADOW_AWARE_SERIALIZE_JS = r"""
() => {
  const VOID_TAGS = new Set(['area','base','br','col','embed','hr','img','input','link','meta','param','source','track','wbr']);

  function escapeText(s) {
    return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  }
  function escapeAttr(s) {
    return s.replace(/&/g, '&amp;').replace(/"/g, '&quot;');
  }

  function serialize(node) {
    if (node.nodeType === Node.TEXT_NODE) return escapeText(node.textContent);
    if (node.nodeType === Node.COMMENT_NODE) return '<!--' + node.textContent + '-->';
    if (node.nodeType !== Node.ELEMENT_NODE) return '';

    const tag = node.tagName.toLowerCase();
    let attrs = '';
    for (const attr of node.attributes) {
      attrs += ' ' + attr.name + '="' + escapeAttr(attr.value) + '"';
    }

    let inner = '';
    if (node.shadowRoot) {
      inner += '<template data-dpa-shadow-root="true">';
      for (const child of node.shadowRoot.childNodes) {
        inner += serialize(child);
      }
      inner += '</template>';
    }
    for (const child of node.childNodes) {
      inner += serialize(child);
    }

    if (VOID_TAGS.has(tag)) return '<' + tag + attrs + '>';
    return '<' + tag + attrs + '>' + inner + '</' + tag + '>';
  }

  return '<!DOCTYPE html>' + serialize(document.documentElement);
}
"""

_VISIBLE_TEXT_JS = """
() => {
    const elements = Array.from(document.querySelectorAll('body *'));
    const texts = [];
    for (const el of elements) {
        const style = window.getComputedStyle(el);
        if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') {
            continue;
        }
        const rect = el.getBoundingClientRect();
        if (rect.width === 0 || rect.height === 0) {
            continue;
        }
        if (el.innerText) {
            texts.push(el.innerText);
        }
    }
    return texts.join('\\n');
}
"""

MAX_VISIBLE_TEXT_ITEMS = 200


def extract_dom(page: Page) -> str:
    """Shadow-aware (see _SHADOW_AWARE_SERIALIZE_JS above); falls back to
    page.content() (no shadow DOM, but never fails) if the custom
    serializer itself throws for any reason -- capturing SOMETHING is
    always preferable to capturing nothing for an edge case this
    serializer didn't anticipate."""
    try:
        return page.evaluate(_SHADOW_AWARE_SERIALIZE_JS)
    except Exception:
        return page.content()


def extract_visible_text(page: Page) -> List[str]:
    raw_text = page.evaluate(_VISIBLE_TEXT_JS)
    lines = [line.strip() for line in raw_text.split("\n") if line.strip()]
    deduped = list(dict.fromkeys(lines))
    if len(deduped) > MAX_VISIBLE_TEXT_ITEMS:
        deduped = deduped[: MAX_VISIBLE_TEXT_ITEMS - 1] + ["[truncated]"]
    return deduped
