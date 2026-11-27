"""Mechanical (non-LLM) verification of a pets_family/pets_pattern judge's
own "found" quotes -- item 4A, PLAN_JUDGE_V2.md. Pure function, no API call,
no Playwright: checks a `raw_snippet` is a REAL quote from the page it claims
to be on, using a NORMALIZED match (not strict substring) -- case/whitespace/
punctuation-insensitive, placeholder-aware (a redacted [TOKEN]/[EMAIL#xxxx]/
[PHONE#xxxx]/[ADDRESS] span in the stored, masked text must not break a match
against a quote the model built around it), and falling back to a high-
token-overlap check for a quote that's a close but not byte-identical
rendering of the real text (whitespace/ordering the model's own output
collapsed slightly differently).

Downgrades a "found" DarkPatternMatch to "not found" when NONE of its
evidence entries' raw_snippet verifies against the full text of the page it
claims -- logged every time, with the quote and page, never silently
dropped. A match with no quotes to check at all (every evidence entry's
raw_snippet is null -- allowed per prompts/pets_family_prompt.v1.txt rule 5,
"leave it null if the exact text can't be captured") is left untouched:
there is nothing to contradict it mechanically.
"""

import re
from typing import Dict, List, Optional, Tuple

from signals.dom_text import full_text

_PLACEHOLDER_RE = re.compile(r"\[(?:TOKEN|EMAIL#[0-9a-f]+|PHONE#[0-9a-f]+|ADDRESS)\]", re.IGNORECASE)
_WHITESPACE_RE = re.compile(r"\s+")
_PUNCT_RE = re.compile(r"[^\w\s]")
_MIN_TOKEN_OVERLAP = 0.8


def _normalize(text: str) -> str:
    """Lowercase, punctuation stripped, whitespace collapsed, every
    masking placeholder collapsed to the same literal word -- so a quote
    built around a redacted value (an email, a phone number, a mailing
    address) still matches the stored (masked) text it was actually
    quoted from, instead of failing just because the real value was
    never in either string to begin with."""
    text = _PLACEHOLDER_RE.sub(" placeholder ", text)
    text = _PUNCT_RE.sub(" ", text.lower())
    text = _WHITESPACE_RE.sub(" ", text).strip()
    return text


def quote_matches_page_text(quote: Optional[str], page_text: str) -> bool:
    """True if `quote` is verifiably present in `page_text`: an exact
    normalized-substring match, or (for a quote whose own normalization
    doesn't appear as one contiguous substring) one whose own tokens are
    at least `_MIN_TOKEN_OVERLAP` present in page_text's own token set.
    A null/empty/whitespace-only quote is never verifiable -- the caller
    (verify_dark_pattern_match) decides what that means for the overall
    match, this function only ever judges a real, non-empty quote."""
    if not quote or not quote.strip():
        return False
    normalized_quote = _normalize(quote)
    if not normalized_quote:
        return False
    normalized_page = _normalize(page_text or "")
    if normalized_quote in normalized_page:
        return True
    page_tokens = set(normalized_page.split())
    quote_tokens = normalized_quote.split()
    if not quote_tokens:
        return False
    hits = sum(1 for t in quote_tokens if t in page_tokens)
    return (hits / len(quote_tokens)) >= _MIN_TOKEN_OVERLAP


def page_text_by_url(episode: Dict, episode_dir: str) -> Dict[str, str]:
    """{page_url_redacted: full masked text}, aggregated across every
    step sharing that URL (a URL can legitimately repeat across steps,
    e.g. a redirect-mismatch retry) -- built once per episode, reused
    for every evidence item being checked."""
    import os

    texts: Dict[str, List[str]] = {}
    for step in episode.get("steps") or []:
        url = step.get("page_url_redacted")
        dom_path = step.get("dom_snapshot_masked_path")
        if not url or not dom_path:
            continue
        full_path = os.path.join(episode_dir, dom_path)
        if not os.path.isfile(full_path):
            continue
        with open(full_path, "r", encoding="utf-8", errors="replace") as f:
            html = f.read()
        texts.setdefault(url, []).append(full_text(html))
    return {url: " ".join(parts) for url, parts in texts.items()}


def verify_dark_pattern_match(
    match: Dict, page_texts: Dict[str, str]
) -> Tuple[Dict, List[Dict]]:
    """Returns (possibly-downgraded match, downgrade_log). Only "found"
    matches are checked -- a "not found" verdict's own evidence entries
    are allowed to simply describe where the judge looked, not a quote
    proving presence (prompts/pets_family_prompt.v1.txt rule 2), so
    there is nothing to mechanically verify there. A single verified
    quote is enough to keep "found" -- the pattern doesn't need every
    piece of offered evidence to be independently bulletproof, just at
    least one real one; this is a floor against a wholly fabricated
    quote, not a re-judgment of the evidence's own relevance (that's
    item 4B's job, not implemented here)."""
    if match.get("status") != "found":
        return match, []

    evidence = match.get("evidence") or []
    quoted_entries = [item for item in evidence if item.get("raw_snippet")]
    if not quoted_entries:
        return match, []  # nothing offered to verify -- not a failure, just unverifiable either way

    any_verified = False
    log: List[Dict] = []
    for item in quoted_entries:
        quote = item.get("raw_snippet")
        page_url = item.get("page_url")
        page_text = page_texts.get(page_url, "")
        if quote_matches_page_text(quote, page_text):
            any_verified = True
        else:
            log.append({
                "pattern_name": match.get("pattern_name"),
                "page_url": page_url,
                "quote": quote,
                "reason": "quote not found on its claimed page (normalized match failed)",
            })

    if any_verified:
        return match, []

    downgraded = dict(match)
    downgraded["status"] = "not found"
    downgraded["matching_confidence"] = 0.0
    note = "[DOWNGRADED by mechanical quote verification -- no quoted evidence could be confirmed on its claimed page.]"
    downgraded["short_rationale"] = f"{match.get('short_rationale', '')} {note}".strip()
    for entry in log:
        entry["downgraded"] = True
    return downgraded, log
