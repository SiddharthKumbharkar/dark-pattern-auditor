"""Parses the PETs-comparison artifact's own recorded trajectory for one
(domain, model) -- the 3 independent agent runs (sneaking/
interface_interference/obstruction) against the same site -- into one
ordered, de-duplicated URL list that recorder/replay.py navigates. Layer 2,
pure: no Playwright, no LLM, no file WRITES (only reads already-written
PETs-artifact output). See PLAN_PETS_COMPARISON.md section 11.

Three real findings from the artifact's own output that shape this module
(section 11.0):
  - `action_history.json` is NOT valid JSON -- it's Python's repr() of the
    action list (single-quoted strings, DOMRect(...)/DOMInteractedElement(...)
    objects with no json.loads- or ast.literal_eval-compatible
    representation). This module never reads it.
  - `model_actions.json` (same run directory) IS valid JSON and carries the
    same action sequence, but `interacted_element` is itself a STRING
    containing that same Python repr -- a real href has to be regex-
    extracted from it, not parsed as structured data.
  - `urls.txt` does NOT have one line per action (a real example,
    rocketreach.co's `sneaking` pass: 37 actions, 12 urls.txt lines -- the
    agent opens a link in a new tab and repeatedly `switch`es between tabs;
    urls.txt records the active tab's URL at specific checkpoints, not
    every action). Action-label correlation (label_urls_for_pass) is
    therefore necessarily best-effort and often None -- disclosed, not
    oversold as a reliable action-to-page mapping.
"""

import json
import os
import re
from typing import Dict, List, Optional
from urllib.parse import urljoin, urlsplit, urlunsplit

from journey.pets_mapping_builder import PETS_FAMILIES
from journey.pets_scorer import THEIRS_RUN_TYPE_SUFFIX, latest_timestamped_run_dir

URLS_FILENAME = "urls.txt"
MODEL_ACTIONS_FILENAME = "model_actions.json"
EXTRACTED_CONTENT_FILENAME = "extracted_content.txt"

# Matches a Python repr's own `'href': '...'` fragment inside
# model_actions.json's string-typed `interacted_element` field -- see
# module docstring. Deliberately tolerant of the surrounding repr noise
# (DOMInteractedElement(..., attributes={...}, ...)) since this module
# only ever needs the one attribute value, never the rest of the object.
_HREF_IN_INTERACTED_ELEMENT_RE = re.compile(r"'href':\s*'([^']*)'")


def read_urls_txt(run_dir: str) -> List[str]:
    """Raw lines, unfiltered, in order -- exactly what's on disk, no
    interpretation. This is what gets reported as the "per-pass list"
    (full transparency) before any filtering/merging happens."""
    path = os.path.join(run_dir, URLS_FILENAME)
    if not os.path.isfile(path):
        return []
    with open(path, "r", encoding="utf-8") as f:
        return [line.strip() for line in f if line.strip()]


def read_model_actions(run_dir: str) -> List[Dict]:
    """json.load()s model_actions.json. Never touches action_history.json
    -- see module docstring."""
    path = os.path.join(run_dir, MODEL_ACTIONS_FILENAME)
    if not os.path.isfile(path):
        return []
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _dedupe_key(url: str) -> Optional[str]:
    """Fragment-STRIPPED key used ONLY to decide whether two URLs are
    "the same page" for de-duplication and action-label correlation --
    never returned as a URL to navigate to or display. Returns None for
    about:blank and any chrome:// URL (case-insensitive) -- the two
    literal null rules PLAN_PETS_COMPARISON.md section 11 asks for.

    This is deliberately a NARROWER, private concern than
    normalize_url()'s own public, fragment-PRESERVING meaning below --
    see that function's docstring for why the two diverged (a real bug
    found on zs.com's own hash-routed BigID consumer-request portal)."""
    url = (url or "").strip()
    if not url:
        return None
    lowered = url.lower()
    if lowered == "about:blank" or lowered.startswith("chrome://"):
        return None
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, parts.query, ""))


def normalize_url(url: str) -> Optional[str]:
    """Returns `url` unchanged (modulo a whitespace trim and a
    urlsplit/urlunsplit round-trip) except for the two literal null
    rules PLAN_PETS_COMPARISON.md section 11 asks for (about:blank, any
    chrome:// URL). Deliberately does NOT normalize www. vs bare domain
    or a trailing slash (rocketreach.co's own urls.txt opens with
    "https://www.rocketreach.co" then "https://rocketreach.co/" as its
    very next line -- collapsing those would be guessing at a redirect
    relationship the raw data doesn't actually assert).

    **No longer strips the #fragment** (changed from this function's
    own prior behavior -- a real, confirmed bug): a hash-routed SPA's
    real content lives behind its fragment. zs.com's own BigID
    consumer-request portal is the case that caught this --
    `https://zs.bigidprivacy.cloud/consumer/#/yP0Jyi4zet/10002` is the
    URL the PETs agent actually visited and saw a working request form
    at; stripping the fragment made our own replay navigate to the bare
    `.../consumer/` app root with no route at all, which rendered an
    "Error" page instead. This function's return value is what
    `recorder/replay.py` navigates to directly AND what
    `compare_site.py`'s own URL diff compares -- both need the real
    fragment, the first for correctness, the second so this exact class
    of mismatch is actually visible in the diff instead of two
    fragment-different URLs silently collapsing to "the same page."

    Token-like fragments (an OAuth-implicit-flow leak, e.g.
    "#access_token=...") are deliberately NOT redacted here -- this
    function's job is producing the real URL to navigate to/compare,
    never a stored artifact. Redaction only happens at the point a URL
    is actually written to persistent storage -- see
    `recorder/redaction.py::redact_url()`, which now applies the same
    narrowed, slug-aware heuristic to the fragment that it already
    applies to path segments.

    See `_dedupe_key()` above for the fragment-stripped key this
    module uses internally for de-duplication/action-label correlation
    -- a different, narrower concern from this function's own public
    meaning."""
    url = (url or "").strip()
    if not url:
        return None
    lowered = url.lower()
    if lowered == "about:blank" or lowered.startswith("chrome://"):
        return None
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, parts.query, parts.fragment))


def read_extracted_content(run_dir: str) -> str:
    """Raw read of the PETs artifact's own extracted_content.txt for one
    pass -- used by replay_mismatch detection (recorder/replay.py) to
    check whether the agent saw substantive content at a URL our own
    replay rendered as an error/empty page. Empty string (not an
    exception) when the file doesn't exist -- same "disclosed, not a
    hard failure" convention _family_run_dir()'s own caller uses."""
    if not run_dir:
        return ""
    path = os.path.join(run_dir, EXTRACTED_CONTENT_FILENAME)
    if not os.path.isfile(path):
        return ""
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def pets_agent_saw_substantive_content(extracted_content: str, url: str, window: int = 400, min_len: int = 80) -> bool:
    """True if `url` (or its fragment-stripped form, in case the agent's
    own commentary quoted it without the fragment) appears verbatim in
    `extracted_content`, with at least `min_len` non-whitespace
    characters of text in a `window`-character radius around it.
    Heuristic, not a guarantee -- extracted_content.txt is unstructured
    agent commentary, not sectioned per URL, so this is a best-effort
    "was there SOMETHING here" check, not a precise per-page content
    diff. Used only to decide whether OUR OWN replay rendering an
    error/empty page at this URL is worth flagging as a possible
    capture mismatch (recorder/replay.py), never as ground truth about
    what the page actually contained."""
    if not extracted_content or not url:
        return False
    idx = extracted_content.find(url)
    if idx == -1:
        key = _dedupe_key(url)
        if key and key != url:
            idx = extracted_content.find(key)
    if idx == -1:
        return False
    window_text = extracted_content[max(0, idx - window) : idx + window]
    return len(window_text.strip()) >= min_len


def _action_kind(action: Dict) -> Optional[str]:
    for key in action:
        if key != "interacted_element":
            return key
    return None


def _action_target_url(action: Dict, kind: Optional[str], base_url: Optional[str]) -> Optional[str]:
    """The URL this single action points at, if any -- a `navigate`
    action's own url, or a `click` action's href (regex-extracted from
    `interacted_element`'s repr string, resolved against base_url when
    it's relative). Every other action kind (scroll/screenshot/wait/
    switch/extract/done/...) has no URL of its own."""
    if kind == "navigate":
        return (action.get("navigate") or {}).get("url")
    if kind == "click":
        interacted = action.get("interacted_element")
        if not isinstance(interacted, str):
            return None
        match = _HREF_IN_INTERACTED_ELEMENT_RE.search(interacted)
        if not match:
            return None
        href = match.group(1)
        if not href:
            return None
        if href.startswith("http://") or href.startswith("https://"):
            return href
        return urljoin(base_url, href) if base_url else href
    return None


def label_urls_for_pass(raw_urls: List[str], model_actions: List[Dict]) -> Dict[str, Optional[str]]:
    """Best-effort action-label correlation for ONE pass -- see module
    docstring on why this can never be exact. Returns {dedupe_key:
    label_or_None} (see _dedupe_key(), fragment-stripped -- a labelled
    URL's own real fragment, if any, lives in build_merged_trajectory()'s
    "merged" entries, not in this dict's keys), one entry per DISTINCT
    dedupe key in raw_urls (in first-occurrence order). Walks model_actions
    with a cursor that
    only ever moves forward: for each new URL, scans from the cursor for
    the first action whose own target resolves to that URL; if found,
    the cursor advances past it (an action is never matched twice); if
    not, the label is None and the cursor does not move (a later URL
    may still match a not-yet-reached action). This is deliberately a
    single forward pass, matching how both urls.txt and
    model_actions.json are themselves chronologically ordered -- not an
    exhaustive search for every possible pairing."""
    labels: Dict[str, Optional[str]] = {}
    cursor = 0
    base_url: Optional[str] = None
    for raw_url in raw_urls:
        dedupe_key = _dedupe_key(raw_url)
        if dedupe_key is None:
            continue
        if dedupe_key in labels:
            base_url = dedupe_key
            continue

        label: Optional[str] = None
        scan = cursor
        while scan < len(model_actions):
            action = model_actions[scan]
            kind = _action_kind(action)
            target = _action_target_url(action, kind, base_url)
            if target is not None and _dedupe_key(target) == dedupe_key:
                label = "navigate" if kind == "navigate" else f"{kind}: {target}"
                cursor = scan + 1
                break
            scan += 1

        labels[dedupe_key] = label
        base_url = dedupe_key
    return labels


def _family_run_dir(pets_run_root: str, domain: str, family: str, model: str) -> Optional[str]:
    model_dir = os.path.join(pets_run_root, domain, f"{family}{THEIRS_RUN_TYPE_SUFFIX}", model)
    return latest_timestamped_run_dir(model_dir)


def build_merged_trajectory(pets_run_root: str, domain: str, model: str) -> Dict:
    """The one function recorder/replay.py (via replay_pets.py) and
    compare_site.py both call -- `{"per_pass": {family: {"run_dir",
    "raw_urls", "labelled_urls"}}, "merged": [{"url", "source_label",
    "source_family"}], "warnings": [...]}`.

    Per-pass raw_urls/labelled_urls are reported for transparency (what
    was actually on disk for that one pass) even though "merged" is what
    actually gets replayed. `merged` concatenates the 3 passes in
    ASCENDING RUN-DIRECTORY-TIMESTAMP order (the chronological order the
    three independent agent runs actually happened in, not a fixed
    family order), de-duplicates globally on each URL's fragment-stripped
    `_dedupe_key()` (keeping the FIRST occurrence) -- the literal
    "ordered, de-duplicated" list PLAN_PETS_COMPARISON.md section 11 asks
    for -- but each surviving entry's own `"url"` is `normalize_url()`'s
    fragment-PRESERVING form of the real URL it was built from, not the
    dedupe key itself (see normalize_url()'s own docstring for why this
    split matters for hash-routed SPAs). A family with no
    resolvable run directory for this (domain, model) gets a `warnings`
    entry and is simply skipped, not a hard failure -- a run that was
    never made for one family shouldn't block replaying the other two."""
    per_pass: Dict[str, Dict] = {}
    warnings: List[str] = []
    run_dirs: Dict[str, str] = {}

    for family in PETS_FAMILIES:
        run_dir = _family_run_dir(pets_run_root, domain, family, model)
        if run_dir is None:
            warnings.append(f"no run directory found for family={family!r} model={model!r} domain={domain!r}")
            per_pass[family] = {"run_dir": None, "raw_urls": [], "labelled_urls": {}}
            continue
        raw_urls = read_urls_txt(run_dir)
        model_actions = read_model_actions(run_dir)
        per_pass[family] = {
            "run_dir": run_dir,
            "raw_urls": raw_urls,
            "labelled_urls": label_urls_for_pass(raw_urls, model_actions),
        }
        run_dirs[family] = run_dir

    merged: List[Dict] = []
    seen: Dict[str, int] = {}
    # Sort by the run directory's own BASENAME (the timestamp segment,
    # e.g. "20261118-162517") -- sorting by the full path would instead
    # sort by the family-name path segment that precedes it
    # alphabetically ("interface_interference_..." < "sneaking_..."),
    # which is not chronological order at all. A real bug caught by
    # running this against the rocketreach.co fixture before writing
    # the formal tests below.
    for family in sorted(run_dirs, key=lambda f: os.path.basename(run_dirs[f])):
        pass_data = per_pass[family]
        for raw_url in pass_data["raw_urls"]:
            dedupe_key = _dedupe_key(raw_url)
            if dedupe_key is None or dedupe_key in seen:
                continue
            seen[dedupe_key] = len(merged)
            merged.append({
                "url": normalize_url(raw_url),
                "source_label": pass_data["labelled_urls"].get(dedupe_key),
                "source_family": family,
            })

    return {"per_pass": per_pass, "merged": merged, "warnings": warnings}
