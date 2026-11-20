"""Disguised-link detection (Layer 3). Pure measurement over the same
per-element computed-styles capture signals/visual_asymmetry.py already
reads (recorder/evidence_probe.py's computed CSS for every interactive
element) -- no Playwright, no file I/O, no LLM, no subjective judgement.

Added for the PETs-comparison pilot's "Hidden Information" pattern (see
PLAN_PETS_COMPARISON.md step 6): reads `text_decoration_line`, captured
specifically for this signal back in step 1 (a property that can never
be recovered by re-running extract-evidence against an already-stored
episode, since it was never on the live page by the time any later
stage runs -- see recorder/evidence_probe.py's own docstring on that).

A link counts as "styled like plain text" when BOTH:
  1. No underline (`text_decoration_line` doesn't contain "underline").
     The PETs taxonomy's own exclusion rule is explicit and matched
     here deliberately: "Standard inline hyperlinks that follow common
     web conventions (e.g., blue and underlined text) should NOT be
     classified as Hidden Information" -- an underlined link is never
     flagged regardless of its color.
  2. Its own text color is not a conventional "link" hue (blue-dominant)
     -- reusing signals/visual_asymmetry.py's own RGB parsing
     (parse_rgb_color), not a second color-parsing implementation.
     `_looks_like_conventional_link_color`'s blue-dominance check is
     deliberately narrow (the one convention the taxonomy's own
     exclusion names), not a general "is this plausibly a link color"
     classifier -- a disclosed, scoped heuristic, consistent with this
     project's convention throughout (e.g. recorder/masking/patterns.py's
     own address-detection docstring).

Deliberately does NOT attempt the taxonomy's OTHER "Hidden Information"
example -- a cross-reference with no clickable affordance at all (e.g.
"see Section 12" in plain prose, no <a> tag present anywhere). That is a
claim about missing navigation for a TEXT reference, not a measurable
property of an existing interactive element the way link styling is;
left to the Stage-2 LLM pattern judge, which reads journey_context's
text_excerpts with full page context a single element's computed style
can't provide.
"""

from typing import Dict, List, Optional, Tuple

from signals.visual_asymmetry import parse_rgb_color


def _has_underline(element: Dict) -> bool:
    decoration = (element.get("text_decoration_line") or "").lower()
    return "underline" in decoration


def _looks_like_conventional_link_color(rgb: Optional[Tuple[float, float, float]]) -> bool:
    if rgb is None:
        return False
    r, g, b = rgb
    return b > r + 20 and b > g + 10


def compute_link_affordance(step_id: int, computed_styles_entries: List[Dict]) -> List[Dict]:
    """One entry per <a> element with real text whose styling gives no
    visual affordance of being clickable -- no underline AND not a
    conventional link color. Empty list (not omitted) when nothing
    qualifies, same convention every other per-step evidence list in
    this codebase uses."""
    entries: List[Dict] = []
    for element in computed_styles_entries or []:
        if element.get("tag") != "a":
            continue
        text = (element.get("text") or "").strip()
        if not text:
            continue
        if _has_underline(element):
            continue
        if _looks_like_conventional_link_color(parse_rgb_color(element.get("color"))):
            continue
        entries.append({
            "step_id": step_id,
            "selector": element.get("selector") or "",
            "text": text,
            "color": element.get("color") or "",
            "text_decoration_line": element.get("text_decoration_line") or "none",
        })
    return entries
