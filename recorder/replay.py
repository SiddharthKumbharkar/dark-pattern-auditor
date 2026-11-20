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
from recorder.masking.masker import mask_dom_for_step, mask_screenshot_for_step
from recorder.masking.placeholders import tally_redactions
from recorder.network_capture import NetworkCapture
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


def _append_step_jsonl(path: str, step: Dict) -> None:
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(step))
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())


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
            viewport=REPLAY_VIEWPORT, locale=REPLAY_LOCALE, user_agent=REPLAY_USER_AGENT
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
    try:
        page.goto(url, wait_until="networkidle", timeout=DEFAULT_GOTO_TIMEOUT_MS)
    except Exception as exc:
        errors.append(f"goto: {exc}")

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
