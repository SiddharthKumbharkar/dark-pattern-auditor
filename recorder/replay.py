"""Replays a PETs-comparison artifact trajectory (Layer 1) -- see
PLAN_PETS_COMPARISON.md section 11. The ONE deliberate, disclosed
exception to "no stage drives a browser autonomously" (ARCHITECTURE.md):
this module drives a browser, but only by navigating, in order, to a
fixed URL sequence it did not choose and cannot deviate from
(journey/pets_trajectory.py::build_merged_trajectory()'s own output) --
never a URL it decided to visit, never a URL from a live model call.
recorder/interactive_v2.py's own "the recorder is passive, never
auto-navigates" rule is untouched and still describes THAT module
exactly; this is a separate, disclosed mode.

Captures each URL through the SAME underlying Layer-1 primitives
interactive_v2.py's own _capture_step() calls (recorder.dom.extract_dom,
recorder.screenshot.capture_screenshot, recorder.evidence_probe.
capture_interactive_elements, recorder.masking.masker.mask_dom_for_step/
mask_screenshot_for_step, recorder.network_capture.NetworkCapture,
recorder.exclusion.is_excluded) -- deliberately NOT by refactoring
interactive_v2.py's own hot loop into a shared core (considered and
rejected: a real risk to that module's existing, heavily-tested behavior
for a feature that doesn't need touching it; see PLAN_PETS_COMPARISON.md
section 11.2's own writeup). The glue duplicated here is the same order
of operations _capture_step already has, nothing new.

No overlay injection, no click-capture JS, no multi-tab tracking -- there
is nothing to observe since nothing is clicked; one step per URL,
action.type == "open_page".
"""

import json
import os
import secrets
import shutil
import tempfile
from datetime import datetime, timezone
from typing import Dict, List, Optional

from playwright.sync_api import sync_playwright

from config.exclusion_rules import load_exclusion_patterns
from config.settings import Config
from journey.pets_mapping_builder import PETS_FAMILIES
from recorder.dom import extract_dom
from recorder.evidence_probe import capture_interactive_elements
from recorder.exclusion import is_excluded
from recorder.interactive_v2 import (
    EPISODE_META_FILENAME,
    STEPS_JSONL_FILENAME,
    _EpisodeMeta,
    _read_steps_jsonl,
    _write_final_episode,
)
from recorder.masking.dom_masker import mask_dom_html
from recorder.masking.masker import mask_dom_for_step, mask_screenshot_for_step, residual_pii_found
from recorder.masking.placeholders import tally_redactions
from recorder.masking.screenshot_masker import black_box_regions
from recorder.network_capture import NetworkCapture
from recorder.pdf_capture import PdfCapture, build_pdf_pseudo_html, extract_pdf, is_pdf_content_type
from recorder.redaction import redact_url
from recorder.screenshot import capture_screenshot

# Matches the PETs-comparison artifact's own BrowserProfile exactly
# (prompts/few_shot_role_prompting_with_CoT/run_openai.py) -- NOT
# interactive_v2.py's own DESKTOP_VIEWPORT (1440x900), which is this
# tool's unrelated default for a human-driven recording.
REPLAY_VIEWPORT = {"width": 1920, "height": 1080}
REPLAY_LOCALE = "en-US"
REPLAY_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
# Matches their own wait_for_network_idle_page_load_time=10.0 exactly.
DEFAULT_SETTLE_SECONDS = 10.0
DEFAULT_GOTO_TIMEOUT_MS = 30_000

# Phrases a real app-level error boundary / "please enable JavaScript"
# fallback / 4xx error page tends to contain -- used by
# _looks_like_error_or_empty_page below. Found on zs.com's own BigID
# consumer-request portal (real text: "Error ... You need to enable
# JavaScript to run this app. Where Are You Unexpected error reCAPTCHA").
# Heuristic, not a guarantee -- see that function's own docstring.
_ERROR_PAGE_MARKERS = (
    "enable javascript",
    "unexpected error",
    "something went wrong",
    "page not found",
    "404 not found",
    "403 forbidden",
    "access denied",
    "you need to enable javascript",
)
_MIN_SUBSTANTIVE_PAGE_TEXT_LEN = 40
# The marker-phrase check below is only applied to a page whose text is
# still this short overall. Real bug, found live-testing zs.com's own
# BigID portal after the fragment fix (see journey/pets_trajectory.py::
# normalize_url()'s own docstring): its REAL, fully-rendered form page
# (5600+ chars, "step 1 of 3", "Welcome to the ZS...") still contains a
# leftover <noscript>-style "You need to enable JavaScript to run this
# app." fallback string in its raw HTML -- common SPA boilerplate,
# present whether or not the app actually mounted. Matching that phrase
# anywhere, regardless of how much real content surrounds it, flagged
# a genuinely fixed, working page as replay_mismatch. A real error-
# boundary page (the pre-fix case this exists to catch) is, in
# practice, short -- its own text was ~190 chars total.
_MAX_PAGE_TEXT_LEN_FOR_MARKER_CHECK = 500


def _looks_like_error_or_empty_page(visible_text: str) -> bool:
    """True for a near-empty page body, OR a SHORT page whose text
    contains a recognizable error-boundary/4xx phrase (see
    _MAX_PAGE_TEXT_LEN_FOR_MARKER_CHECK's own comment on why length-
    gating the marker check matters). Heuristic, not a guarantee -- a
    real, legitimately short/plain page (e.g. a bare "thank you"
    confirmation) could in principle still trip this; this is only
    ever used to flag a step for human review (replay_mismatch), never
    to silently drop or alter captured data."""
    text = (visible_text or "").strip()
    if len(text) < _MIN_SUBSTANTIVE_PAGE_TEXT_LEN:
        return True
    if len(text) > _MAX_PAGE_TEXT_LEN_FOR_MARKER_CHECK:
        return False
    lowered = text.lower()
    return any(marker in lowered for marker in _ERROR_PAGE_MARKERS)


def _append_step_jsonl(path: str, step: Dict) -> None:
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(step))
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())


def _read_download_bytes(page, errors: List[str]) -> Optional[bytes]:
    """Called only after page.goto() itself raised "Download is
    starting" -- the download event has, confirmed empirically, already
    fired by that point, so this resolves near-instantly (no risk of
    paying page.goto()'s own full timeout a second time)."""
    try:
        download = page.wait_for_event("download", timeout=15_000)
        download_path = download.path()
    except Exception as exc:
        errors.append(f"pdf_download: {exc}")
        return None
    if not download_path:
        return None
    try:
        with open(download_path, "rb") as f:
            return f.read()
    except Exception as exc:
        errors.append(f"pdf_download_read: {exc}")
        return None


def _write_episode_meta(path: str, meta: _EpisodeMeta) -> None:
    tmp_path = path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(meta.to_dict(), f, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp_path, path)


def replay_pets_trajectory(
    *,
    storage_dir: str,
    episode_id: str,
    site_domain: str,
    sector: str,
    goal_id: str,
    goal_description: str,
    operator: str,
    config: Config,
    merged_trajectory: Dict,
    pets_run_root: str,
    pets_model: str,
    headless: bool = True,
    settle_seconds: float = DEFAULT_SETTLE_SECONDS,
    exclusion_patterns: Optional[List[str]] = None,
) -> Dict:
    """Drives a single Playwright page through
    merged_trajectory["merged"] in order (see
    journey/pets_trajectory.py::build_merged_trajectory()), capturing
    each through the same Layer-1 primitives interactive_v2.py uses, and
    returns the final episode dict -- same return contract as
    InteractiveRecorderV2.start()/finalize(). Privacy-strict abort
    (config.privacy.strict + residual PII found) stops the loop early,
    same as interactive_v2.py's own PrivacyValidationError path, but
    still finalizes and returns whatever was captured up to that point.
    """
    episode_dir = os.path.join(storage_dir, episode_id)
    screenshots_dir = os.path.join(episode_dir, "screenshots")
    dom_dir = os.path.join(episode_dir, "dom")
    computed_styles_dir = os.path.join(episode_dir, "computed_styles")
    os.makedirs(screenshots_dir, exist_ok=True)
    os.makedirs(dom_dir, exist_ok=True)
    os.makedirs(computed_styles_dir, exist_ok=True)

    steps_jsonl_path = os.path.join(episode_dir, STEPS_JSONL_FILENAME)
    episode_meta_path = os.path.join(episode_dir, EPISODE_META_FILENAME)

    patterns = exclusion_patterns if exclusion_patterns is not None else load_exclusion_patterns()
    field_denylist = config.privacy.field_denylist
    query_param_denylist = config.privacy.query_param_denylist

    # Raw (unmasked) screenshots are written here, OUTSIDE the episode
    # folder, and never anywhere else -- same rule interactive_v2.py's
    # own _raw_tmp_dir follows (CLAUDE.md: raw values never reach
    # storage). Deleted at the end unless privacy.keep_raw_artifacts.
    raw_tmp_dir = tempfile.mkdtemp(prefix=f"dpa_replay_raw_{episode_id}_")

    merged = merged_trajectory.get("merged") or []

    # Pre-read every pass's own extracted_content.txt once, for the
    # replay_mismatch check below (see journey/pets_trajectory.py's own
    # read_extracted_content()/pets_agent_saw_substantive_content()) --
    # a per-step re-read would just re-read the same handful of files
    # once per step for no benefit.
    from journey.pets_trajectory import read_extracted_content

    pets_extracted_content = "\n".join(
        content
        for content in (
            read_extracted_content(pass_data.get("run_dir"))
            for pass_data in (merged_trajectory.get("per_pass") or {}).values()
        )
        if content
    )

    started_at = datetime.now(timezone.utc).isoformat()
    masking_salt = secrets.token_hex(8)
    meta = _EpisodeMeta(
        episode_id=episode_id,
        site_url=merged[0]["url"] if merged else "",
        site_domain=site_domain,
        sector=sector,
        goal_id=goal_id,
        goal_description=goal_description,
        revisit_index=0,
        device_context="desktop",
        locale=REPLAY_LOCALE,
        paired_episode_id=None,
        operator=operator,
        started_at=started_at,
        masking_salt=masking_salt,
    )
    _write_episode_meta(episode_meta_path, meta)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=headless)
        context = browser.new_context(
            viewport=REPLAY_VIEWPORT, locale=REPLAY_LOCALE, user_agent=REPLAY_USER_AGENT,
            # Chromium sometimes treats a direct PDF navigation as a
            # download rather than rendering it -- accept_downloads=True
            # is required for page.on("download") to ever fire instead
            # of silently failing the navigation. See _capture_replay_step's
            # own PDF-detection path below.
            accept_downloads=True,
        )
        page = context.new_page()
        network = None
        if config.capture.capture_network:
            try:
                cdp = context.new_cdp_session(page)
                network = NetworkCapture(cdp, query_param_denylist)
            except Exception as exc:
                print(f"  Warning: could not attach CDP network capture: {exc}")

        strict_abort = False
        try:
            for step_id, entry in enumerate(merged, start=1):
                url = entry["url"]
                step = _capture_replay_step(
                    page=page,
                    step_id=step_id,
                    url=url,
                    source_label=entry.get("source_label"),
                    raw_tmp_dir=raw_tmp_dir,
                    screenshots_dir=screenshots_dir,
                    dom_dir=dom_dir,
                    computed_styles_dir=computed_styles_dir,
                    field_denylist=field_denylist,
                    query_param_denylist=query_param_denylist,
                    masking_salt=masking_salt,
                    network=network,
                    exclusion_patterns=patterns,
                    settle_seconds=settle_seconds,
                    strict=config.privacy.strict,
                    screenshot_full_page=config.capture.screenshot_full_page,
                    pets_extracted_content=pets_extracted_content,
                )
                if step.pop("_masking_issue_found", False):
                    meta.masking_issue_found = True
                redaction_kinds = step.pop("_redaction_kinds", [])
                if redaction_kinds:
                    meta.redactions_applied.extend(tally_redactions(step_id, redaction_kinds))
                should_abort = step.pop("_strict_abort", False)

                _append_step_jsonl(steps_jsonl_path, step)
                meta.step_count = step_id
                _write_episode_meta(episode_meta_path, meta)

                target_desc = step["action"].get("source_label") or step["action"]["type"]
                print(f"  Step {step_id:>3} ({step['action']['type']:<9}) {target_desc}  {step['page_url_redacted']}")

                if should_abort:
                    strict_abort = True
                    break
        finally:
            try:
                context.close()
            except Exception:
                pass
            try:
                browser.close()
            except Exception:
                pass

    if config.privacy.keep_raw_artifacts:
        print(f"  privacy.keep_raw_artifacts is set -- raw screenshots kept at {raw_tmp_dir}")
    else:
        shutil.rmtree(raw_tmp_dir, ignore_errors=True)

    if strict_abort:
        print("  Replay stopped early (privacy.strict): residual PII found in masked output.")

    meta.ended_at = datetime.now(timezone.utc).isoformat()
    _write_episode_meta(episode_meta_path, meta)
    steps = _read_steps_jsonl(steps_jsonl_path)

    replay_source = {
        "pets_run_root": pets_run_root,
        "pets_model": pets_model,
        "source_runs": {
            family: (merged_trajectory.get("per_pass", {}).get(family) or {}).get("run_dir")
            for family in PETS_FAMILIES
        },
        "replayed_at": meta.ended_at,
    }
    return _write_final_episode(
        episode_dir, meta, steps, config, collection_mode="replay", replay_source=replay_source
    )


def _capture_replay_step(
    *,
    page,
    step_id: int,
    url: str,
    source_label: Optional[str],
    raw_tmp_dir: str,
    screenshots_dir: str,
    dom_dir: str,
    computed_styles_dir: str,
    field_denylist: Optional[List[str]],
    query_param_denylist: Optional[List[str]],
    masking_salt: str,
    network: Optional[NetworkCapture],
    exclusion_patterns: List[str],
    settle_seconds: float,
    strict: bool,
    screenshot_full_page: bool = True,
    pets_extracted_content: str = "",
) -> Dict:
    """One step for one URL. Returns a Step-shaped dict plus three
    caller-only bookkeeping keys stripped before writing
    (_masking_issue_found/_redaction_kinds/_strict_abort) -- kept out of
    the returned dict's own persisted shape rather than threading extra
    return values through, since this function already returns a dict."""
    timestamp = datetime.now(timezone.utc).isoformat()
    step: Dict = {
        "step_id": step_id,
        "timestamp": timestamp,
        "action": {
            "type": "open_page",
            "selector": None,
            "bounding_box": None,
            "input_redacted": False,
            "source_label": source_label,
        },
        "screenshot_path": None,
        "screenshot_masked_path": None,
        "dom_snapshot_path": None,
        "dom_snapshot_masked_path": None,
        "network_events": [],
        "page_url_redacted": "",
        "viewport": REPLAY_VIEWPORT,
        "capture_error": None,
        "tab_id": "main",
        "computed_styles_path": None,
        "capture_excluded": False,
        "exclusion_reason": None,
        "pdf_page_screenshot_paths": None,
        "replay_mismatch": False,
        "replay_mismatch_reason": None,
    }

    excluded, matched_pattern = is_excluded(url, exclusion_patterns)
    if excluded:
        try:
            step["page_url_redacted"] = redact_url(url, query_param_denylist)
        except Exception as exc:
            step["capture_error"] = f"url: {exc}"
        step["capture_excluded"] = True
        step["exclusion_reason"] = matched_pattern
        return step

    errors: List[str] = []
    # Chromium (as launched by Playwright, PDF viewer disabled) treats a
    # DIRECT PDF navigation as a download, not a render -- page.goto()
    # itself raises "Download is starting" and never returns a Response
    # at all (confirmed empirically; see PLAN_PETS_COMPARISON.md section
    # 11's follow-up, vrtcal.com's own policy PDFs). Deliberately NOT
    # wrapped in page.expect_download() preemptively -- that blocks for
    # its own timeout on EVERY normal (non-PDF) navigation with nothing
    # to catch, confirmed empirically to add real, unacceptable delay
    # per step. Checking the goto() exception message first, and only
    # THEN waiting for the already-fired "download" event, costs
    # nothing extra for the common (non-PDF) case and resolves near-
    # instantly for the PDF case (the event has already fired by the
    # time goto()'s own exception propagates).
    goto_error: Optional[str] = None
    response = None
    pdf_bytes: Optional[bytes] = None
    # True only for the download-triggered path -- page.url is PROVABLY
    # stale in that case (confirmed empirically against vrtcal.com's
    # real PDFs: a download-aborted navigation never actually commits,
    # so page.url stays at whatever page preceded it -- a real bug this
    # flag exists to avoid repeating). For the content-type-detected
    # path, goto() succeeded normally, so page.url correctly reflects
    # the final URL (including after a real redirect) and should be
    # preferred, same as the non-PDF path below already does.
    pdf_via_download = False
    try:
        response = page.goto(url, wait_until="networkidle", timeout=DEFAULT_GOTO_TIMEOUT_MS)
    except Exception as exc:
        goto_error = f"goto: {exc}"
        if "Download is starting" in str(exc):
            pdf_bytes = _read_download_bytes(page, errors)
            if pdf_bytes is not None:
                pdf_via_download = True

    if pdf_bytes is None and response is not None:
        try:
            content_type = response.headers.get("content-type")
        except Exception:
            content_type = None
        if is_pdf_content_type(content_type):
            try:
                pdf_bytes = response.body()
            except Exception as exc:
                errors.append(f"pdf_body: {exc}")

    if pdf_bytes is not None:
        # The goto() itself may have "failed" (net::ERR_ABORTED) purely
        # because the navigation turned into a download -- that's not a
        # real error once we have the bytes anyway, so goto_error is
        # deliberately NOT added to errors in this branch.
        if pdf_via_download:
            actual_url = url
        else:
            try:
                actual_url = page.url if page.url and page.url != "about:blank" else url
            except Exception:
                actual_url = url
        pdf_step = _capture_pdf_step(
            pdf_bytes=pdf_bytes,
            step_id=step_id,
            source_label=source_label,
            raw_tmp_dir=raw_tmp_dir,
            screenshots_dir=screenshots_dir,
            dom_dir=dom_dir,
            field_denylist=field_denylist,
            query_param_denylist=query_param_denylist,
            masking_salt=masking_salt,
            actual_url=actual_url,
            strict=strict,
        )
        if errors:
            existing = pdf_step.get("capture_error")
            pdf_step["capture_error"] = "; ".join(errors + ([existing] if existing else []))
        if network is not None:
            try:
                pdf_step["network_events"] = network.drain()
            except Exception as exc:
                existing = pdf_step.get("capture_error")
                note = f"network: {exc}"
                pdf_step["capture_error"] = "; ".join([existing, note]) if existing else note
        return pdf_step

    if goto_error:
        errors.append(goto_error)

    try:
        page.wait_for_timeout(settle_seconds * 1000)
    except Exception:
        pass

    try:
        actual_url = page.url
    except Exception:
        actual_url = None
    if actual_url:
        from journey.pets_trajectory import normalize_url

        if normalize_url(actual_url) != normalize_url(url):
            errors.append(f"redirect_mismatch: expected {url!r}, got {actual_url!r}")

    raw_screenshot_path = os.path.join(raw_tmp_dir, f"step_{step_id:03d}_raw.png")
    screenshot_captured = False
    try:
        capture_screenshot(page, raw_screenshot_path, full_page=screenshot_full_page)
        screenshot_captured = True
    except Exception as exc:
        errors.append(f"screenshot: {exc}")

    dom_html: Optional[str] = None
    try:
        dom_html = extract_dom(page)
    except Exception as exc:
        errors.append(f"dom: {exc}")

    if dom_html is not None and pets_extracted_content:
        from journey.pets_trajectory import pets_agent_saw_substantive_content
        from signals.dom_text import full_text

        visible_text = full_text(dom_html)
        if _looks_like_error_or_empty_page(visible_text) and pets_agent_saw_substantive_content(
            pets_extracted_content, url
        ):
            step["replay_mismatch"] = True
            step["replay_mismatch_reason"] = (
                "our replay rendered an error/empty page at this URL, but the PETs agent's own "
                "extracted content for this URL looked substantive"
            )

    redaction_kinds: List[str] = []
    masking_issue_found = False
    strict_abort = False
    boxes_to_black_out: List[Dict] = []
    if dom_html is not None:
        mask_result = mask_dom_for_step(page, dom_html, field_denylist, masking_salt)
        if mask_result.error:
            errors.append(f"dom_masking: {mask_result.error}")
        elif mask_result.residual_pii_found:
            masking_issue_found = True
            errors.append("dom_masking: residual PII found in masked output -- artifact withheld")
            strict_abort = strict
        else:
            dom_filename = f"step_{step_id:03d}.html"
            dom_path = os.path.join(dom_dir, dom_filename)
            with open(dom_path, "w", encoding="utf-8") as f:
                f.write(mask_result.masked_dom_html)
            step["dom_snapshot_masked_path"] = f"dom/{dom_filename}"
            redaction_kinds.extend(mask_result.dom_redaction_kinds)
            boxes_to_black_out = mask_result.boxes_to_black_out

    if screenshot_captured:
        masked_filename = f"step_{step_id:03d}_masked.png"
        masked_path = os.path.join(screenshots_dir, masked_filename)
        screenshot_error = mask_screenshot_for_step(raw_screenshot_path, masked_path, boxes_to_black_out)
        if screenshot_error:
            errors.append(f"screenshot_masking: {screenshot_error}")
        else:
            step["screenshot_masked_path"] = f"screenshots/{masked_filename}"

    try:
        interactive_elements = capture_interactive_elements(page)
        styles_filename = f"step_{step_id:03d}.json"
        styles_path = os.path.join(computed_styles_dir, styles_filename)
        with open(styles_path, "w", encoding="utf-8") as f:
            json.dump(interactive_elements, f)
        step["computed_styles_path"] = f"computed_styles/{styles_filename}"
    except Exception as exc:
        errors.append(f"computed_styles: {exc}")

    try:
        step["page_url_redacted"] = redact_url(actual_url or url, query_param_denylist)
    except Exception as exc:
        errors.append(f"url: {exc}")

    if network is not None:
        try:
            step["network_events"] = network.drain()
        except Exception as exc:
            errors.append(f"network: {exc}")

    if errors:
        step["capture_error"] = "; ".join(errors)

    step["_masking_issue_found"] = masking_issue_found
    step["_redaction_kinds"] = redaction_kinds
    step["_strict_abort"] = strict_abort
    return step


# A box large enough to cover any real page render, clipped to the
# actual image bounds by black_box_regions() itself -- simpler than
# reading the image's own dimensions first just to build an exact box.
_FULL_PAGE_BLACKOUT_BOX = [{"x": 0, "y": 0, "width": 1_000_000, "height": 1_000_000}]


def _capture_pdf_step(
    *,
    pdf_bytes: bytes,
    step_id: int,
    source_label: Optional[str],
    raw_tmp_dir: str,
    screenshots_dir: str,
    dom_dir: str,
    field_denylist: Optional[List[str]],
    query_param_denylist: Optional[List[str]],
    masking_salt: str,
    actual_url: str,
    strict: bool,
) -> Dict:
    """The PDF-specific capture path (recorder/pdf_capture.py) --
    extracted text/links become the step's DOM-equivalent artifact
    (same dom_snapshot_masked_path field every HTML step uses, so
    forms.py/dom_text.py/claims.py/link_affordance.py read it with zero
    changes on their end), masked exactly like any other stored DOM.

    Page images are masked at PAGE granularity, not sub-region: there is
    no live DOM to compute a bounding box from for PDF content, so a
    page whose own text needed ANY redaction gets its ENTIRE rendered
    image blacked out rather than left showing what was just redacted
    in the text artifact -- safety-first, deliberately coarser than
    regular screenshot masking (disclosed, not silently assumed safe)."""
    step: Dict = {
        "step_id": step_id,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "action": {
            "type": "open_pdf",
            "selector": None,
            "bounding_box": None,
            "input_redacted": False,
            "source_label": source_label,
        },
        "screenshot_path": None,
        "screenshot_masked_path": None,
        "dom_snapshot_path": None,
        "dom_snapshot_masked_path": None,
        "network_events": [],
        "page_url_redacted": "",
        "viewport": REPLAY_VIEWPORT,
        "capture_error": None,
        "tab_id": "main",
        "computed_styles_path": None,
        "capture_excluded": False,
        "exclusion_reason": None,
        "pdf_page_screenshot_paths": None,
        "replay_mismatch": False,
        "replay_mismatch_reason": None,
    }

    errors: List[str] = []
    redaction_kinds: List[str] = []
    masking_issue_found = False
    strict_abort = False

    capture = extract_pdf(pdf_bytes)
    if capture.error:
        errors.append(f"pdf_extract: {capture.error}")

    full_pseudo_html = build_pdf_pseudo_html(capture)
    mask_result = mask_dom_html(full_pseudo_html, form_fields=[], field_denylist=field_denylist, salt=masking_salt)
    if residual_pii_found(mask_result.masked_html):
        masking_issue_found = True
        errors.append("dom_masking: residual PII found in masked output -- artifact withheld")
        strict_abort = strict
    else:
        dom_filename = f"step_{step_id:03d}.html"
        dom_path = os.path.join(dom_dir, dom_filename)
        with open(dom_path, "w", encoding="utf-8") as f:
            f.write(mask_result.masked_html)
        step["dom_snapshot_masked_path"] = f"dom/{dom_filename}"
        redaction_kinds.extend(mask_result.redaction_kinds)

    page_screenshot_paths: List[str] = []
    for i, image_png in enumerate(capture.page_images_png):
        if image_png is None:
            continue
        page_capture = PdfCapture(
            page_texts=[capture.page_texts[i]],
            page_links=[capture.page_links[i] if i < len(capture.page_links) else []],
        )
        page_mask_result = mask_dom_html(
            build_pdf_pseudo_html(page_capture), form_fields=[], field_denylist=field_denylist, salt=masking_salt
        )
        page_needs_blackout = bool(page_mask_result.redaction_kinds) or residual_pii_found(page_mask_result.masked_html)

        raw_page_path = os.path.join(raw_tmp_dir, f"step_{step_id:03d}_pdf_page_{i + 1}_raw.png")
        try:
            with open(raw_page_path, "wb") as f:
                f.write(image_png)
            masked_filename = f"step_{step_id:03d}_pdf_page_{i + 1}_masked.png"
            masked_path = os.path.join(screenshots_dir, masked_filename)
            if page_needs_blackout:
                black_box_regions(raw_page_path, masked_path, _FULL_PAGE_BLACKOUT_BOX)
            else:
                shutil.copyfile(raw_page_path, masked_path)
            page_screenshot_paths.append(f"screenshots/{masked_filename}")
        except Exception as exc:
            errors.append(f"pdf_page_image[{i + 1}]: {exc}")

    if page_screenshot_paths:
        step["pdf_page_screenshot_paths"] = page_screenshot_paths
        step["screenshot_masked_path"] = page_screenshot_paths[0]  # page 1 -- the canonical representative

    try:
        step["page_url_redacted"] = redact_url(actual_url, query_param_denylist)
    except Exception as exc:
        errors.append(f"url: {exc}")

    if errors:
        step["capture_error"] = "; ".join(errors)

    step["_masking_issue_found"] = masking_issue_found
    step["_redaction_kinds"] = redaction_kinds
    step["_strict_abort"] = strict_abort
    return step
