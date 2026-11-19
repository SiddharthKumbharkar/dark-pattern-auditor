"""Captures computed CSS + geometry for interactive elements (Layer 1).

Extends the recorder specifically for signals/visual_asymmetry.py, which
needs computed (post-stylesheet) color/font-size/position data that plain
DOM HTML never carries (inline styles and classes don't tell you what a
browser actually rendered). Written once per step to computed_styles/
alongside screenshots/ and dom/, so the evidence extractor
(journey/evidence_extractor.py) can compute everything from the stored
episode alone, with no live page involved -- this file is the only place
in the whole evidence-extraction path that touches Playwright.

`text_decoration_line` (added for the PETs-comparison pipeline's planned
signals/link_affordance.py -- see PLAN_PETS_COMPARISON.md) is captured for
every element here, not just `a` tags, for the same reason `color`/
`background_color` already are: this JS runs once per step over the whole
interactive-element set, and narrowing the selector or conditionally
reading one more computed-style property per element would cost more to
reason about than it saves. A disguised link (present but styled with no
underline, no contrast cue) is exactly the thing this field exists to let
a later signal detect -- CANNOT be recovered by re-running extract-evidence
against an already-stored episode, since it was never on the live page by
the time any later stage runs; this must be captured at record time.

`aria_label` also feeds signals/stated_vs_actual.py: an icon-only control
(e.g. an SVG "x" close button with no visible innerText) is otherwise
invisible to that signal entirely -- `text` comes back empty, and an empty
label is a real "nothing to label this with" result, not something to
guess at from geometry/icon shape. aria-label is the one other place a
control's own claimed purpose legitimately lives in the DOM, so it's
captured as an explicit fallback source, not a substitute for `text`.
"""

from typing import Dict, List

from playwright.sync_api import Page

_INTERACTIVE_ELEMENTS_JS = r"""
() => {
  function cssSelector(el) {
    if (!el || el.nodeType !== 1) return null;
    if (el.id) return '#' + el.id;
    const parts = [];
    let node = el;
    let depth = 0;
    while (node && node.nodeType === 1 && depth < 4) {
      let part = node.tagName.toLowerCase();
      if (node.classList && node.classList.length) {
        part += '.' + Array.from(node.classList).slice(0, 2).join('.');
      } else if (node.parentElement) {
        const siblings = Array.from(node.parentElement.children).filter((c) => c.tagName === node.tagName);
        if (siblings.length > 1) part += ':nth-of-type(' + (siblings.indexOf(node) + 1) + ')';
      }
      parts.unshift(part);
      node = node.parentElement;
      depth += 1;
    }
    return parts.join(' > ');
  }

  const selector = 'button, a, input[type="submit"], input[type="button"], ' +
    '[role="button"], input[type="checkbox"], input[type="radio"]';
  const elements = Array.from(document.querySelectorAll(selector));

  return elements.map((el, index) => {
    const rect = el.getBoundingClientRect();
    const style = window.getComputedStyle(el);
    const text = ((el.innerText || el.value) || '').trim().slice(0, 100);
    return {
      selector: cssSelector(el),
      tag: el.tagName.toLowerCase(),
      role: el.getAttribute('role') || '',
      text: text,
      aria_label: (el.getAttribute('aria-label') || '').trim().slice(0, 100),
      dom_order: index,
      tab_index: el.tabIndex,
      // document-relative, matching the full-page screenshot's pixel
      // space (see recorder/masking/browser_probe.py's identical convention).
      bounding_box: { x: rect.x + window.scrollX, y: rect.y + window.scrollY, width: rect.width, height: rect.height },
      color: style.color,
      background_color: style.backgroundColor,
      font_size_px: parseFloat(style.fontSize) || null,
      text_decoration_line: style.textDecorationLine || 'none',
      // Viewport-relative (NOT scroll-adjusted): true if the element was
      // outside the visible area at the moment of capture, i.e. what the
      // screenshot's "fold" actually was for this step.
      is_below_fold: rect.top >= window.innerHeight,
    };
  });
}
"""


def capture_interactive_elements(page: Page) -> List[Dict]:
    try:
        return page.evaluate(_INTERACTIVE_ELEMENTS_JS) or []
    except Exception:
        return []
