"""End-to-end test: record two real, linked episodes (a quick signup and
a deliberately restrictive cancel flow -- the same fixture shape as
tests/test_attribute_runner_e2e.py), run the real evidence/group-evidence/
attribute pipeline, then build real payloads for all 3 roles and check the
actual files written to disk against genuine computed evidence, not mocks.
"""

import json
import os
import subprocess
import sys

import pytest

from attribute_agents.base import ATTRIBUTES
from config.settings import Config
from journey.attribute_runner import run_attributes
from journey.evidence_extractor import extract_evidence
from journey.group_evidence_extractor import extract_group_evidence
from journey.schema_migration import load_episode
from llm.payload_builder import MAX_ENTRIES_PER_LIST, PayloadBuildError, _build_coordinator, _tagged_elements, build_payload
from recorder.interactive_v2 import InteractiveRecorderV2

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SIGNUP_HTML = """<!DOCTYPE html>
<html><body>
<h1>Create your account</h1>
<button id="accept-btn" type="button"
  style="background:#000;color:#fff;font-size:20px;padding:14px;">Yes, sign me up</button>
<button id="reject-btn" type="button"
  style="background:#f5f5f5;color:#f0f0f0;font-size:8px;padding:2px;">No thanks</button>
</body></html>
"""

CANCEL_STEP1_HTML = """<!DOCTYPE html>
<html><body>
<h1>Manage membership</h1>
<a id="next-link" href="cancel2.html">Continue to cancel</a>
</body></html>
"""

CANCEL_STEP2_HTML = """<!DOCTYPE html>
<html><body>
<div role="dialog" aria-modal="true">
<h1>Before you go</h1>
<p>Notwithstanding any prior communication, failure to not decline this retention offer
shall not be deemed an unequivocal, irrevocable non-acceptance of continued billing
absent explicit, unambiguous disaffirmance hereof.</p>
<p data-disclosure="cancellation-fee">Cancelling now will incur a fee, charged to your card on file.</p>
<button id="unsub-btn" type="button">Cancel my membership</button>
</div>
</body></html>
"""


@pytest.fixture
def site_dir(tmp_path):
    site = tmp_path / "site"
    site.mkdir()
    (site / "signup.html").write_text(SIGNUP_HTML, encoding="utf-8")
    (site / "cancel1.html").write_text(CANCEL_STEP1_HTML, encoding="utf-8")
    (site / "cancel2.html").write_text(CANCEL_STEP2_HTML, encoding="utf-8")
    return site


def _record(storage_dir, episode_id, site_url, goal_id, paired_episode_id, actions):
    rec = InteractiveRecorderV2(
        storage_dir=storage_dir,
        episode_id=episode_id,
        site_url=site_url,
        site_domain="payload-demo.local",
        sector="ecommerce",
        goal_id=goal_id,
        goal_description="payload builder e2e test",
        operator="test-operator",
        config=Config(),
        paired_episode_id=paired_episode_id,
    )
    page = rec.launch(headless=True)
    try:
        rec._poll_tick()
        for act in actions:
            act(page)
            rec._poll_tick()
    finally:
        rec._teardown_browser()
        rec._cleanup_raw_artifacts()
    rec.finalize()
    return rec.episode_dir


@pytest.fixture
def pipeline(tmp_path, site_dir):
    """Records signup+cancel, runs evidence/group-evidence/attributes on
    both -- the full real pipeline build_payload() assumes has already run."""
    storage_dir = str(tmp_path / "storage")

    signup_dir = _record(
        storage_dir, "episode_payload_signup", (site_dir / "signup.html").as_uri(),
        "complete_signup", "episode_payload_cancel", actions=[],
    )
    cancel_dir = _record(
        storage_dir, "episode_payload_cancel", (site_dir / "cancel1.html").as_uri(),
        "cancel_subscription", "episode_payload_signup",
        actions=[lambda page: page.click("#next-link"), lambda page: page.click("#unsub-btn")],
    )

    extract_evidence(signup_dir)
    extract_evidence(cancel_dir)
    extract_group_evidence("payload-demo.local", "complete_signup", storage_dir)
    extract_group_evidence("payload-demo.local", "cancel_subscription", storage_dir)
    run_attributes(signup_dir, storage_dir=storage_dir)
    run_attributes(cancel_dir, storage_dir=storage_dir)

    payload_root = str(tmp_path / "payload")
    return {
        "storage_dir": storage_dir,
        "payload_root": payload_root,
        "signup_dir": signup_dir,
        "cancel_dir": cancel_dir,
    }


# -- argument validation (no recording needed) ----------------------------


def test_role_must_be_one_of_the_three(tmp_path):
    with pytest.raises(PayloadBuildError):
        build_payload(str(tmp_path), role="not_a_real_role")


def test_attribute_role_requires_attribute_argument(tmp_path):
    with pytest.raises(PayloadBuildError, match="attribute"):
        build_payload(str(tmp_path), role="attribute", attribute=None)


def test_attribute_role_rejects_unknown_attribute_name(tmp_path):
    with pytest.raises(PayloadBuildError):
        build_payload(str(tmp_path), role="attribute", attribute="not_a_real_attribute")


def test_non_attribute_role_rejects_an_attribute_argument(tmp_path):
    with pytest.raises(PayloadBuildError, match="only valid with --role attribute"):
        build_payload(str(tmp_path), role="triage", attribute="asymmetry")


# -- preconditions enforced against a real (but not fully processed) episode --


def test_build_payload_requires_evidence_extraction_first(tmp_path, site_dir):
    storage_dir = str(tmp_path / "storage")
    episode_dir = _record(
        storage_dir, "episode_no_evidence_yet", (site_dir / "signup.html").as_uri(),
        "complete_signup", None, actions=[],
    )
    with pytest.raises(PayloadBuildError, match="extract-evidence"):
        build_payload(episode_dir, role="triage", storage_dir=storage_dir, payload_root=str(tmp_path / "payload"))


def test_coordinator_role_requires_attributes_to_have_run(tmp_path, site_dir):
    storage_dir = str(tmp_path / "storage")
    episode_dir = _record(
        storage_dir, "episode_no_attributes_yet", (site_dir / "signup.html").as_uri(),
        "complete_signup", None, actions=[],
    )
    extract_evidence(episode_dir)
    with pytest.raises(PayloadBuildError, match="run-attributes"):
        build_payload(
            episode_dir, role="coordinator", storage_dir=storage_dir, payload_root=str(tmp_path / "payload")
        )


# -- triage role -----------------------------------------------------------


def test_triage_role_full_file_structure_and_content(pipeline):
    manifest = build_payload(
        pipeline["cancel_dir"], role="triage", storage_dir=pipeline["storage_dir"], payload_root=pipeline["payload_root"]
    )
    payload_dir = manifest["payload_dir"]

    for filename in ("prompt.txt", "evidence_summary.json", "response_schema.json", "manifest.json", "INSTRUCTIONS.txt"):
        assert os.path.isfile(os.path.join(payload_dir, filename)), f"missing {filename}"
    assert os.path.isdir(os.path.join(payload_dir, "screenshots"))

    prompt_text = open(os.path.join(payload_dir, "prompt.txt"), encoding="utf-8").read()
    assert "<<" not in prompt_text, "unfilled placeholder leaked into prompt.txt"
    assert "episode_payload_cancel" in prompt_text

    evidence_summary = json.load(open(os.path.join(payload_dir, "evidence_summary.json"), encoding="utf-8"))
    assert evidence_summary["episode_id"] == "episode_payload_cancel"
    assert "evidence" in evidence_summary
    assert "steps" in evidence_summary
    assert evidence_summary["group_evidence"] is not None

    response_schema = json.load(open(os.path.join(payload_dir, "response_schema.json"), encoding="utf-8"))
    assert response_schema["properties"]["attribute_triage"]["minItems"] == len(ATTRIBUTES)

    # Triage is a broad pass -- every step with a masked screenshot is included.
    screenshots = sorted(os.listdir(os.path.join(payload_dir, "screenshots")))
    assert len(screenshots) == 3
    assert len(manifest["screenshot_step_mapping"]) == 3


# -- journey_context (PLAN_PETS_COMPARISON.md item B) ----------------------


def test_journey_context_present_for_every_step_regardless_of_role(pipeline):
    # Covers the WHOLE journey -- unlike screenshots, never scoped to a
    # role's own relevant step_ids (see build_journey_context()'s docstring).
    for role, kwargs in (("triage", {}), ("attribute", {"attribute": "complexity"}), ("coordinator", {})):
        manifest = build_payload(
            pipeline["cancel_dir"], role=role, storage_dir=pipeline["storage_dir"],
            payload_root=pipeline["payload_root"], **kwargs,
        )
        evidence_summary = json.load(
            open(os.path.join(manifest["payload_dir"], "evidence_summary.json"), encoding="utf-8")
        )
        context = evidence_summary["journey_context"]
        assert {c["step_id"] for c in context} == {1, 2, 3}  # the cancel episode's full 3 steps


def test_journey_context_entry_shape(pipeline):
    manifest = build_payload(
        pipeline["cancel_dir"], role="coordinator", storage_dir=pipeline["storage_dir"], payload_root=pipeline["payload_root"],
    )
    evidence_summary = json.load(
        open(os.path.join(manifest["payload_dir"], "evidence_summary.json"), encoding="utf-8")
    )
    entry = next(c for c in evidence_summary["journey_context"] if c["step_id"] == 1)
    assert set(entry) == {"step_id", "url", "title", "text_excerpts", "links", "forms"}
    assert entry["url"]
    assert entry["title"] == "Manage membership"  # CANCEL_STEP1_HTML's own <h1>, no <title> tag
    assert "Manage membership" in entry["text_excerpts"] or any(
        "Continue to cancel" in t for t in entry["text_excerpts"]
    )


def test_journey_context_links_reuse_computed_styles_capture(pipeline):
    manifest = build_payload(
        pipeline["cancel_dir"], role="coordinator", storage_dir=pipeline["storage_dir"], payload_root=pipeline["payload_root"],
    )
    evidence_summary = json.load(
        open(os.path.join(manifest["payload_dir"], "evidence_summary.json"), encoding="utf-8")
    )
    step1 = next(c for c in evidence_summary["journey_context"] if c["step_id"] == 1)
    assert any(link["text"] == "Continue to cancel" for link in step1["links"])


def test_journey_context_forms_reused_verbatim_from_evidence_forms(pipeline):
    manifest = build_payload(
        pipeline["cancel_dir"], role="coordinator", storage_dir=pipeline["storage_dir"], payload_root=pipeline["payload_root"],
    )
    episode = load_episode(os.path.join(pipeline["cancel_dir"], "episode.json"))
    evidence_summary = json.load(
        open(os.path.join(manifest["payload_dir"], "evidence_summary.json"), encoding="utf-8")
    )
    forms_by_step = {f["step_id"]: f for f in episode["evidence"]["forms"]}
    for context_entry in evidence_summary["journey_context"]:
        assert context_entry["forms"] == forms_by_step[context_entry["step_id"]]["fields"]


def test_journey_context_missing_dom_degrades_to_empty_strings_not_a_crash():
    from llm.payload_builder import build_journey_context

    episode = {"steps": [{"step_id": 1, "page_url_redacted": "https://example.com/", "dom_snapshot_masked_path": None, "computed_styles_path": None}], "evidence": {}}
    context = build_journey_context(episode, "/nonexistent/dir")
    assert context == [{"step_id": 1, "url": "https://example.com/", "title": "", "text_excerpts": [], "links": [], "forms": []}]


def test_triage_screenshots_are_byte_identical_to_the_stored_masked_files_never_raw(pipeline):
    manifest = build_payload(
        pipeline["cancel_dir"], role="triage", storage_dir=pipeline["storage_dir"], payload_root=pipeline["payload_root"]
    )
    payload_dir = manifest["payload_dir"]
    for entry in manifest["screenshot_step_mapping"]:
        copied = open(os.path.join(payload_dir, "screenshots", entry["filename"]), "rb").read()
        original = open(
            os.path.join(pipeline["cancel_dir"], "screenshots", entry["filename"]), "rb"
        ).read()
        assert copied == original


# -- attribute role ----------------------------------------------------


def test_attribute_role_scopes_evidence_and_screenshots_to_that_attribute(pipeline):
    manifest = build_payload(
        pipeline["cancel_dir"], role="attribute", attribute="restriction",
        storage_dir=pipeline["storage_dir"], payload_root=pipeline["payload_root"],
    )
    payload_dir = manifest["payload_dir"]
    assert manifest["attribute"] == "restriction"
    assert "attribute/restriction" in payload_dir.replace(os.sep, "/")

    evidence_summary = json.load(open(os.path.join(payload_dir, "evidence_summary.json"), encoding="utf-8"))
    assert set(evidence_summary["relevant_evidence"].keys()) <= {"friction_metrics", "path_deviation"}
    assert "paired_flow_comparison" in evidence_summary["relevant_group_evidence"]
    # Attributes not relevant to restriction must not leak in.
    assert "complexity_metrics" not in evidence_summary["relevant_evidence"]
    assert "visual_asymmetry" not in evidence_summary["relevant_evidence"]

    # code_agent_result is the real, already-computed restriction verdict.
    assert evidence_summary["code_agent_result"]["attribute"] == "restriction"
    assert evidence_summary["code_agent_result"]["agent_type"] == "code"

    # Screenshots are scoped to evidence_pointers' step_ids only -- not
    # every step in the episode (cancel has 3 steps total).
    mapped_step_ids = {e["step_id"] for e in manifest["screenshot_step_mapping"]}
    pointer_step_ids = {p["step_id"] for p in evidence_summary["evidence_pointers"] if p["step_id"] is not None}
    assert mapped_step_ids == pointer_step_ids
    assert mapped_step_ids  # restriction fired in this fixture, so this must be non-empty
    assert mapped_step_ids < {1, 2, 3} or mapped_step_ids == {1, 2, 3}  # always a subset of real steps

    # Every pointer shown to the human/LLM already carries a ui_region --
    # read from the extractor's own tagging, never left for the model to
    # invent (Issue 2).
    assert evidence_summary["evidence_pointers"]
    for pointer in evidence_summary["evidence_pointers"]:
        assert "ui_region" in pointer and pointer["ui_region"]


def test_attribute_response_schema_matches_assess_output_shape(pipeline):
    manifest = build_payload(
        pipeline["signup_dir"], role="attribute", attribute="asymmetry",
        storage_dir=pipeline["storage_dir"], payload_root=pipeline["payload_root"],
    )
    schema = json.load(open(os.path.join(manifest["payload_dir"], "response_schema.json"), encoding="utf-8"))
    assert set(schema["required"]) == {"attribute", "verdict", "severity", "confidence", "evidence_pointers", "reasoning"}
    assert schema["properties"]["attribute"]["const"] == "asymmetry"
    # agent_version/agent_type are NOT asked of the model -- they're
    # mechanical metadata attached afterward (see INSTRUCTIONS.txt).
    assert "agent_version" not in schema["properties"]
    assert "agent_type" not in schema["properties"]
    # visual_claim_unverified is OPTIONAL (Issue 4) -- present as a
    # property but not required, since it only applies when reasoning
    # makes a visual claim.
    assert "visual_claim_unverified" in schema["properties"]
    assert "visual_claim_unverified" not in schema["required"]
    # ui_region is required on every evidence_pointers entry (Issue 2).
    pointer_schema = schema["properties"]["evidence_pointers"]["items"]
    assert "ui_region" in pointer_schema["required"]


def test_stub_attribute_still_surfaces_its_raw_evidence_even_though_code_result_is_empty(pipeline):
    # covertness is an explicit Stage-2 stub (always not_assessable, empty
    # evidence_pointers) -- but its raw input (visual_asymmetry) still
    # exists and should still reach the human/LLM, otherwise the whole
    # point of a manual Stage-2 pass on this attribute is defeated.
    manifest = build_payload(
        pipeline["signup_dir"], role="attribute", attribute="covertness",
        storage_dir=pipeline["storage_dir"], payload_root=pipeline["payload_root"],
    )
    evidence_summary = json.load(
        open(os.path.join(manifest["payload_dir"], "evidence_summary.json"), encoding="utf-8")
    )
    assert evidence_summary["code_agent_result"]["verdict"] == "not_assessable"
    assert evidence_summary["code_agent_result"]["evidence_pointers"] == []
    assert evidence_summary["code_agent_result"]["reasoning"] == "requires LLM judgement — Stage 2"
    assert evidence_summary["relevant_evidence"]["visual_asymmetry"]  # non-empty raw evidence
    assert evidence_summary["evidence_pointers"]  # synthesized from raw evidence, not empty
    assert manifest["screenshot_step_mapping"]  # screenshots derived from those synthesized pointers


def test_information_hiding_falls_back_to_every_step_screenshot_when_price_drift_is_empty(pipeline):
    # information_hiding is mapped to price_drift only -- this fixture's
    # cancel episode has no price data at all (price_drift.increases is
    # empty), so the narrow evidence-key routing produces zero
    # screenshots on its own. A withheld term that isn't a numeric price
    # (the real shape of this project's planted instance -- a late fee
    # disclosure) would otherwise reach the judge with NO visual grounding
    # at all. Must fall back to every step in the episode instead.
    manifest = build_payload(
        pipeline["cancel_dir"], role="attribute", attribute="information_hiding",
        storage_dir=pipeline["storage_dir"], payload_root=pipeline["payload_root"],
    )
    evidence_summary = json.load(
        open(os.path.join(manifest["payload_dir"], "evidence_summary.json"), encoding="utf-8")
    )
    assert evidence_summary["relevant_evidence"].get("price_drift", {}).get("increases") == []
    mapped_step_ids = {e["step_id"] for e in manifest["screenshot_step_mapping"]}
    assert mapped_step_ids == {1, 2, 3}  # every step in this 3-step episode, not zero


def test_information_hiding_surfaces_disclosure_tagged_elements_from_ui_regions(pipeline):
    # CANCEL_STEP2_HTML's fee <p> carries data-disclosure="cancellation-fee"
    # -- non-interactive text recorder/evidence_probe.py's capture never
    # sees, so it has no computed_styles entry and never reaches
    # relevant_evidence via price_drift/claims. signals/ui_regions.py's
    # disclosure pass still gives it a real selector in
    # episode.evidence.ui_regions; this is what makes that selector (and
    # its text) actually visible in the payload text a judge reads, not
    # just in the backend region_map used for ingest-time validation.
    manifest = build_payload(
        pipeline["cancel_dir"], role="attribute", attribute="information_hiding",
        storage_dir=pipeline["storage_dir"], payload_root=pipeline["payload_root"],
    )
    evidence_summary = json.load(
        open(os.path.join(manifest["payload_dir"], "evidence_summary.json"), encoding="utf-8")
    )
    disclosure_elements = evidence_summary["relevant_evidence"]["disclosure_elements"]
    # cancel2.html (and its fee <p>) is on screen across both step 2 (the
    # navigation that lands there) and step 3 (#unsub-btn doesn't navigate
    # away) -- one entry per step the element was actually captured at,
    # same as an interactive element persisting across steps would produce.
    assert {e["step_id"] for e in disclosure_elements} == {2, 3}
    for entry in disclosure_elements:
        assert entry["selector"]  # a real, non-empty, taggable selector
        assert entry["text"] == "Cancelling now will incur a fee, charged to your card on file."
        assert entry["region"] == "cancellation_flow"


def test_information_hiding_relevant_evidence_includes_forms_and_submission_methods(pipeline):
    # PLAN_PETS_COMPARISON.md step 3: information_hiding now also reads
    # signals/forms.py / signals/submission_methods.py -- present (even
    # if empty, since this fixture has no real <form>) alongside
    # price_drift, not replacing it.
    manifest = build_payload(
        pipeline["cancel_dir"], role="attribute", attribute="information_hiding",
        storage_dir=pipeline["storage_dir"], payload_root=pipeline["payload_root"],
    )
    evidence_summary = json.load(
        open(os.path.join(manifest["payload_dir"], "evidence_summary.json"), encoding="utf-8")
    )
    assert "forms" in evidence_summary["relevant_evidence"]
    assert "submission_methods" in evidence_summary["relevant_evidence"]
    assert "price_drift" in evidence_summary["relevant_evidence"]  # unchanged, still present


def test_covertness_does_not_get_forms_or_submission_methods():
    # Scoped to information_hiding only -- covertness still awaits
    # signals/link_affordance.py (step 5), see ATTRIBUTE_EVIDENCE_MAP's
    # own comment.
    from llm.payload_builder import ATTRIBUTE_EVIDENCE_MAP

    assert "forms" not in ATTRIBUTE_EVIDENCE_MAP["covertness"]["episode"]
    assert "submission_methods" not in ATTRIBUTE_EVIDENCE_MAP["covertness"]["episode"]


def test_information_hiding_evidence_pointers_derived_from_a_real_form_and_webform(tmp_path):
    # A dedicated, self-contained recording (not the shared `pipeline`
    # fixture, which has no <form> anywhere) -- proves
    # _pointers_from_forms/_pointers_from_submission_methods actually
    # drive screenshot inclusion when real data exists, not just the
    # "present but empty" case already covered above.
    site = tmp_path / "site"
    site.mkdir()
    (site / "privacy.html").write_text(
        """<!DOCTYPE html>
        <html><body>
        <h1>California Privacy Rights</h1>
        <form>
          <input name="email" type="email" required placeholder="Email">
        </form>
        </body></html>
        """,
        encoding="utf-8",
    )
    storage_dir = str(tmp_path / "storage")
    rec = InteractiveRecorderV2(
        storage_dir=storage_dir, episode_id="episode_ih_forms_test",
        site_url=(site / "privacy.html").as_uri(), site_domain="privacy-forms-test.local",
        sector="other", goal_id="ccpa_right_to_access", goal_description="information_hiding forms test",
        operator="test-operator", config=Config(),
    )
    rec.launch(headless=True)
    try:
        rec._poll_tick()
    finally:
        rec._teardown_browser()
        rec._cleanup_raw_artifacts()
    rec.finalize()

    extract_evidence(rec.episode_dir)
    run_attributes(rec.episode_dir, storage_dir=storage_dir)
    payload_root = str(tmp_path / "payload")
    manifest = build_payload(
        rec.episode_dir, role="attribute", attribute="information_hiding",
        storage_dir=storage_dir, payload_root=payload_root,
    )
    evidence_summary = json.load(
        open(os.path.join(manifest["payload_dir"], "evidence_summary.json"), encoding="utf-8")
    )
    pointer_signals = {p["signal"] for p in evidence_summary["evidence_pointers"]}
    assert "forms.fields" in pointer_signals
    assert "submission_methods" in pointer_signals
    # the one real step is included via these pointers (information_hiding
    # also falls back to every step regardless -- see the existing
    # fallback test above -- but this confirms the pointers themselves
    # resolved correctly, not just the fallback).
    assert manifest["screenshot_step_mapping"]


def test_covertness_does_not_get_disclosure_elements(pipeline):
    # Scoped to information_hiding only -- covertness's payload (already
    # validated on a real run) must stay exactly as it was; this new field
    # must never appear in its evidence_summary.json.
    manifest = build_payload(
        pipeline["cancel_dir"], role="attribute", attribute="covertness",
        storage_dir=pipeline["storage_dir"], payload_root=pipeline["payload_root"],
    )
    evidence_summary = json.load(
        open(os.path.join(manifest["payload_dir"], "evidence_summary.json"), encoding="utf-8")
    )
    assert "disclosure_elements" not in evidence_summary["relevant_evidence"]


def test_tagged_elements_lists_the_real_region_vocabulary_for_information_hiding(pipeline):
    # tagged_elements is the general prevention fix (Issue: LLM invents a
    # plausible ui_region for a screenshot-only element instead of writing
    # "unclassified") -- it must expose the REAL (step_id, selector) ->
    # region vocabulary for every step this payload shows a screenshot
    # for, not just the disclosure-tagged fee.
    manifest = build_payload(
        pipeline["cancel_dir"], role="attribute", attribute="information_hiding",
        storage_dir=pipeline["storage_dir"], payload_root=pipeline["payload_root"],
    )
    evidence_summary = json.load(
        open(os.path.join(manifest["payload_dir"], "evidence_summary.json"), encoding="utf-8")
    )
    tagged_elements = evidence_summary["tagged_elements"]
    assert tagged_elements  # non-empty: real interactive + disclosure tags exist in this fixture
    for entry in tagged_elements:
        assert set(entry) >= {"step_id", "selector", "region"}
    # the disclosure-tagged fee selector is itself part of the real
    # vocabulary, same region as disclosure_elements reported it
    fee_entries = [e for e in tagged_elements if e.get("text") == "Cancelling now will incur a fee, charged to your card on file."]
    assert fee_entries and all(e["region"] == "cancellation_flow" for e in fee_entries)


def test_tagged_elements_is_present_for_every_attribute_not_only_information_hiding(pipeline):
    # Unlike disclosure_elements (scoped to information_hiding only),
    # tagged_elements is the general anti-hallucination vocabulary and
    # must be given to every attribute's payload.
    manifest = build_payload(
        pipeline["cancel_dir"], role="attribute", attribute="covertness",
        storage_dir=pipeline["storage_dir"], payload_root=pipeline["payload_root"],
    )
    evidence_summary = json.load(
        open(os.path.join(manifest["payload_dir"], "evidence_summary.json"), encoding="utf-8")
    )
    assert evidence_summary["tagged_elements"]


def test_tagged_elements_never_truncates_out_a_disclosure_entry():
    # Regression: a busy page can have well over MAX_ENTRIES_PER_LIST
    # interactive tags before the flow even reaches a disclosure element
    # several steps later. If the disclosure entry got capped away too,
    # tagged_elements would contradict relevant_evidence.disclosure_elements
    # (uncapped) -- the model would see the fee's real region in one place
    # and "not listed, so use unclassified" in the other, exactly the
    # self-inflicted mistake this mechanism exists to prevent.
    plenty_of_interactive_tags = [
        {"step_id": 1, "selector": f"button.nav-{i}", "region": "unclassified"} for i in range(MAX_ENTRIES_PER_LIST + 10)
    ]
    disclosure_tag = {
        "step_id": 6, "selector": "p.fee-disclosure", "region": "cancellation_flow", "text": "A ₹199 fee applies.",
    }
    episode = {"evidence": {"ui_regions": plenty_of_interactive_tags + [disclosure_tag]}}

    tagged_elements, truncated = _tagged_elements(episode, step_ids=[1, 6])

    assert truncated == MAX_ENTRIES_PER_LIST + 10 - MAX_ENTRIES_PER_LIST  # only the interactive overflow counted
    assert disclosure_tag in tagged_elements  # never dropped, regardless of interactive tag volume
    assert len(tagged_elements) == MAX_ENTRIES_PER_LIST + 1  # capped interactive + the one disclosure entry


def test_covertness_falls_back_to_every_step_screenshot_in_addition_to_any_asymmetry_pairs(pipeline):
    # covertness is mapped to visual_asymmetry only -- this fixture's
    # cancel episode has no accept/reject button pair at all (a single
    # "Cancel my membership" button), so the narrow evidence-key routing
    # produces zero screenshots on its own. A covert element that isn't
    # part of an asymmetric pair (the real shape of this project's
    # planted instance -- a buried, pre-checked opt-in) would otherwise
    # never be shown to the judge. Must fall back to every step.
    manifest = build_payload(
        pipeline["cancel_dir"], role="attribute", attribute="covertness",
        storage_dir=pipeline["storage_dir"], payload_root=pipeline["payload_root"],
    )
    evidence_summary = json.load(
        open(os.path.join(manifest["payload_dir"], "evidence_summary.json"), encoding="utf-8")
    )
    assert evidence_summary["relevant_evidence"].get("visual_asymmetry") == []
    mapped_step_ids = {e["step_id"] for e in manifest["screenshot_step_mapping"]}
    assert mapped_step_ids == {1, 2, 3}


def test_covertness_relevant_evidence_includes_link_affordance(pipeline):
    # PLAN_PETS_COMPARISON.md step 6: covertness now also reads
    # signals/link_affordance.py -- present (even if empty, since this
    # fixture's one <a> renders with the browser's own default
    # underline+blue styling) alongside visual_asymmetry, not replacing it.
    manifest = build_payload(
        pipeline["cancel_dir"], role="attribute", attribute="covertness",
        storage_dir=pipeline["storage_dir"], payload_root=pipeline["payload_root"],
    )
    evidence_summary = json.load(
        open(os.path.join(manifest["payload_dir"], "evidence_summary.json"), encoding="utf-8")
    )
    assert "link_affordance" in evidence_summary["relevant_evidence"]
    assert "visual_asymmetry" in evidence_summary["relevant_evidence"]  # unchanged, still present


def test_covertness_evidence_pointers_derived_from_a_real_disguised_link(tmp_path):
    # A dedicated, self-contained recording (not the shared `pipeline`
    # fixture, which has no disguised link anywhere) -- proves
    # _pointers_from_link_affordance() actually drives screenshot
    # inclusion when a real disguised link exists.
    site = tmp_path / "site"
    site.mkdir()
    (site / "privacy.html").write_text(
        """<!DOCTYPE html>
        <html><body>
        <h1>California Privacy Rights</h1>
        <a href="request.html" style="color: black; text-decoration: none;">Privacy Rights Request</a>
        </body></html>
        """,
        encoding="utf-8",
    )
    storage_dir = str(tmp_path / "storage")
    rec = InteractiveRecorderV2(
        storage_dir=storage_dir, episode_id="episode_covertness_link_test",
        site_url=(site / "privacy.html").as_uri(), site_domain="covertness-link-test.local",
        sector="other", goal_id="ccpa_right_to_access", goal_description="covertness link_affordance test",
        operator="test-operator", config=Config(),
    )
    rec.launch(headless=True)
    try:
        rec._poll_tick()
    finally:
        rec._teardown_browser()
        rec._cleanup_raw_artifacts()
    rec.finalize()

    extract_evidence(rec.episode_dir)
    run_attributes(rec.episode_dir, storage_dir=storage_dir)
    payload_root = str(tmp_path / "payload")
    manifest = build_payload(
        rec.episode_dir, role="attribute", attribute="covertness",
        storage_dir=storage_dir, payload_root=payload_root,
    )
    evidence_summary = json.load(
        open(os.path.join(manifest["payload_dir"], "evidence_summary.json"), encoding="utf-8")
    )
    assert len(evidence_summary["relevant_evidence"]["link_affordance"]) == 1
    pointer_signals = {p["signal"] for p in evidence_summary["evidence_pointers"]}
    assert "link_affordance" in pointer_signals


def test_other_attributes_are_not_affected_by_the_full_flow_screenshot_fallback(pipeline):
    # The fallback is scoped to exactly covertness/information_hiding --
    # restriction (which DOES have real, non-empty evidence in this
    # fixture) must stay narrowly scoped to its own evidence_pointers'
    # steps, not silently widen to every step too.
    manifest = build_payload(
        pipeline["cancel_dir"], role="attribute", attribute="restriction",
        storage_dir=pipeline["storage_dir"], payload_root=pipeline["payload_root"],
    )
    mapped_step_ids = {e["step_id"] for e in manifest["screenshot_step_mapping"]}
    assert mapped_step_ids  # restriction has real evidence in this fixture
    assert mapped_step_ids != {1, 2, 3}  # narrowly scoped, not widened by the full-flow fallback


def test_prompt_definition_and_code_agent_note_come_from_the_versioned_prompt_files(pipeline):
    manifest = build_payload(
        pipeline["signup_dir"], role="attribute", attribute="complexity",
        storage_dir=pipeline["storage_dir"], payload_root=pipeline["payload_root"],
    )
    prompt_text = open(os.path.join(manifest["payload_dir"], "prompt.txt"), encoding="utf-8").read()
    assert "Attribute under assessment: complexity" in prompt_text
    assert "reading grade" in prompt_text.lower() or "option" in prompt_text.lower()
    assert manifest["prompt_version"] == "attribute_prompt.v1"
    assert manifest["prompt_file"] == os.path.join("prompts", "attribute_prompt.v1.txt")


# -- coordinator role --------------------------------------------------


def test_coordinator_role_synthesizes_all_attribute_results_and_scopes_screenshots(pipeline):
    manifest = build_payload(
        pipeline["cancel_dir"], role="coordinator", storage_dir=pipeline["storage_dir"], payload_root=pipeline["payload_root"]
    )
    payload_dir = manifest["payload_dir"]

    evidence_summary = json.load(open(os.path.join(payload_dir, "evidence_summary.json"), encoding="utf-8"))
    assert len(evidence_summary["attribute_results"]) == len(ATTRIBUTES)
    assert "outcome" in evidence_summary

    response_schema = json.load(open(os.path.join(payload_dir, "response_schema.json"), encoding="utf-8"))
    # overall_verdict/top_findings/human_review_recommended/summary are no
    # longer asked of the coordinator -- they're computed by build_output.py
    # from episode.attributes.results, not authored (Issue 1). The
    # coordinator's own job shrinks to naming pattern combinations already
    # grouped by ui_region for it.
    assert set(response_schema["required"]) == {"pattern_combinations"}
    assert "overall_verdict" not in response_schema["properties"]
    assert "top_findings" not in response_schema["properties"]

    # region_groups/page_level_co_occurrence are code-computed and handed
    # to the coordinator, not something it derives itself.
    assert "region_groups" in evidence_summary
    assert "page_level_co_occurrence" in evidence_summary

    # Screenshots: union of evidence_pointers from fires/unsure attributes only.
    firing_step_ids = set()
    for result in evidence_summary["attribute_results"]:
        if result["verdict"] in ("fires", "unsure"):
            firing_step_ids.update(p["step_id"] for p in result["evidence_pointers"] if p["step_id"] is not None)
    mapped_step_ids = {e["step_id"] for e in manifest["screenshot_step_mapping"]}
    assert mapped_step_ids == firing_step_ids
    assert mapped_step_ids  # this fixture's cancel flow has real firing attributes


def test_coordinator_falls_back_to_first_and_last_step_when_nothing_fires():
    episode = {
        "episode": {"episode_id": "e1"},
        "outcome": {},
        "steps": [{"step_id": 1}, {"step_id": 2}, {"step_id": 3}],
        "attributes": {
            "results": [
                {"attribute": "asymmetry", "verdict": "no", "severity": None, "confidence": 0.7,
                 "evidence_pointers": [], "reasoning": "clean", "agent_version": "x", "agent_type": "code"},
                {"attribute": "complexity", "verdict": "not_assessable", "severity": None, "confidence": 0.0,
                 "evidence_pointers": [], "reasoning": "n/a", "agent_version": "x", "agent_type": "code"},
            ]
        },
    }
    _summary, step_ids = _build_coordinator(episode)
    assert step_ids == [1, 3]


# -- pets_family role (PLAN_PETS_COMPARISON.md item A) -----------------------


def test_pets_family_role_requires_family_argument(tmp_path):
    with pytest.raises(PayloadBuildError, match="--family"):
        build_payload(str(tmp_path), role="pets_family", storage_dir=str(tmp_path), payload_root=str(tmp_path))


def test_pets_family_role_rejects_unknown_family(tmp_path):
    with pytest.raises(PayloadBuildError, match="--family"):
        build_payload(
            str(tmp_path), role="pets_family", family="not_a_real_family",
            storage_dir=str(tmp_path), payload_root=str(tmp_path),
        )


def test_family_argument_rejected_on_a_non_pets_family_role(tmp_path):
    with pytest.raises(PayloadBuildError, match="--family is only valid"):
        build_payload(
            str(tmp_path), role="triage", family="sneaking",
            storage_dir=str(tmp_path), payload_root=str(tmp_path),
        )


def test_pets_family_full_file_structure_and_content(pipeline):
    manifest = build_payload(
        pipeline["cancel_dir"], role="pets_family", family="sneaking",
        storage_dir=pipeline["storage_dir"], payload_root=pipeline["payload_root"],
    )
    payload_dir = manifest["payload_dir"]
    assert payload_dir.endswith(os.path.join("pets_family", "sneaking"))

    for filename in ("prompt.txt", "evidence_summary.json", "response_schema.json", "manifest.json", "INSTRUCTIONS.txt"):
        assert os.path.isfile(os.path.join(payload_dir, filename)), f"missing {filename}"

    prompt_text = open(os.path.join(payload_dir, "prompt.txt"), encoding="utf-8").read()
    assert "<<" not in prompt_text, "unfilled placeholder leaked into prompt.txt"
    assert "Family:       sneaking" in prompt_text
    assert "Conflicting Information" in prompt_text  # from PATTERN_LIST
    assert "Information Without Context" in prompt_text
    assert "Forced Registration" in prompt_text

    evidence_summary = json.load(open(os.path.join(payload_dir, "evidence_summary.json"), encoding="utf-8"))
    assert evidence_summary["family"] == "sneaking"
    assert {p["name"] for p in evidence_summary["patterns"]} == {
        "Conflicting Information", "Information Without Context", "Forced Registration",
    }
    assert "journey_context" in evidence_summary  # every role gets this, see item B

    response_schema = json.load(open(os.path.join(payload_dir, "response_schema.json"), encoding="utf-8"))
    assert response_schema["properties"]["dark_patterns_detected"]["minItems"] == 3
    assert response_schema["properties"]["dark_patterns_detected"]["maxItems"] == 3
    pattern_enum = response_schema["properties"]["dark_patterns_detected"]["items"]["properties"]["pattern_name"]["enum"]
    assert set(pattern_enum) == {"Conflicting Information", "Information Without Context", "Forced Registration"}

    assert manifest["family"] == "sneaking"
    assert manifest["attribute"] is None
    assert manifest["prompt_version"] == "pets_family_prompt.v1"


def test_pets_family_response_schema_has_no_visual_claim_escape_hatch():
    from llm.payload_builder import _pets_family_response_schema

    schema = _pets_family_response_schema("sneaking", ["Conflicting Information"])
    evidence_item_props = schema["properties"]["dark_patterns_detected"]["items"]["properties"]["evidence"]["items"]["properties"]
    assert "visual_claim_unverified" not in evidence_item_props
    match_props = schema["properties"]["dark_patterns_detected"]["items"]["properties"]
    assert "visual_claim_unverified" not in match_props


def test_pets_family_routes_attribute_verdicts_and_signal_evidence(pipeline):
    # "sneaking" routes deception (Conflicting Information) and
    # information_hiding+complexity (Information Without Context) --
    # confirms routing pulls real, already-computed data across every
    # pattern in the family, not just the first one.
    manifest = build_payload(
        pipeline["cancel_dir"], role="pets_family", family="sneaking",
        storage_dir=pipeline["storage_dir"], payload_root=pipeline["payload_root"],
    )
    evidence_summary = json.load(
        open(os.path.join(manifest["payload_dir"], "evidence_summary.json"), encoding="utf-8")
    )
    routed_attrs = {v["attribute"] for v in evidence_summary["routed_attribute_verdicts"]}
    assert routed_attrs == {"deception", "information_hiding", "complexity"}
    assert "submission_methods" in evidence_summary["routed_signal_evidence"]


def test_pets_family_each_of_three_families_builds_successfully(pipeline):
    for family in ("sneaking", "interface_interference", "obstruction"):
        manifest = build_payload(
            pipeline["cancel_dir"], role="pets_family", family=family,
            storage_dir=pipeline["storage_dir"], payload_root=pipeline["payload_root"],
        )
        assert manifest["family"] == family


# -- pets_pattern role (PLAN_JUDGE_V2.md items 1/3/4A) ----------------------


def test_pets_pattern_role_requires_pattern_argument(tmp_path):
    with pytest.raises(PayloadBuildError, match="--pattern"):
        build_payload(str(tmp_path), role="pets_pattern", storage_dir=str(tmp_path), payload_root=str(tmp_path))


def test_pets_pattern_role_rejects_unknown_pattern(tmp_path):
    with pytest.raises(PayloadBuildError, match="--pattern"):
        build_payload(
            str(tmp_path), role="pets_pattern", pattern="Not A Real Pattern",
            storage_dir=str(tmp_path), payload_root=str(tmp_path),
        )


def test_pattern_argument_rejected_on_a_non_pets_pattern_role(tmp_path):
    with pytest.raises(PayloadBuildError, match="--pattern is only valid"):
        build_payload(
            str(tmp_path), role="triage", pattern="Conflicting Information",
            storage_dir=str(tmp_path), payload_root=str(tmp_path),
        )


def test_pets_pattern_full_file_structure_and_content(pipeline):
    manifest = build_payload(
        pipeline["cancel_dir"], role="pets_pattern", pattern="Conflicting Information",
        storage_dir=pipeline["storage_dir"], payload_root=pipeline["payload_root"],
    )
    payload_dir = manifest["payload_dir"]
    assert payload_dir.endswith(os.path.join("pets_pattern", "conflicting_information"))

    for filename in (
        "prompt.txt", "prompt_specific.txt", "evidence_summary.json",
        "response_schema.json", "manifest.json", "INSTRUCTIONS.txt",
    ):
        assert os.path.isfile(os.path.join(payload_dir, filename)), f"missing {filename}"

    shared_text = open(os.path.join(payload_dir, "prompt.txt"), encoding="utf-8").read()
    specific_text = open(os.path.join(payload_dir, "prompt_specific.txt"), encoding="utf-8").read()
    assert "<<" not in shared_text, "unfilled placeholder leaked into prompt.txt"
    assert "<<" not in specific_text, "unfilled placeholder leaked into prompt_specific.txt"
    assert "Conflicting Information" in specific_text
    assert "Conflicting Information" not in shared_text  # shared half is pattern-agnostic

    evidence_summary = json.load(open(os.path.join(payload_dir, "evidence_summary.json"), encoding="utf-8"))
    assert evidence_summary["pattern"]["name"] == "Conflicting Information"
    assert "journey_context" not in evidence_summary  # lives in prompt.txt's shared section instead

    response_schema = json.load(open(os.path.join(payload_dir, "response_schema.json"), encoding="utf-8"))
    assert response_schema["properties"]["dark_patterns_detected"]["minItems"] == 1
    assert response_schema["properties"]["dark_patterns_detected"]["maxItems"] == 1
    pattern_enum = response_schema["properties"]["dark_patterns_detected"]["items"]["properties"]["pattern_name"]["enum"]
    assert set(pattern_enum) == {"Conflicting Information"}

    assert manifest["pattern"] == "Conflicting Information"
    assert manifest["family"] is None
    assert manifest["attribute"] is None


def test_pets_pattern_response_schema_has_no_visual_claim_escape_hatch():
    from llm.payload_builder import _pets_pattern_response_schema

    schema = _pets_pattern_response_schema("Conflicting Information")
    evidence_item_props = schema["properties"]["dark_patterns_detected"]["items"]["properties"]["evidence"]["items"]["properties"]
    assert "visual_claim_unverified" not in evidence_item_props
    match_props = schema["properties"]["dark_patterns_detected"]["items"]["properties"]
    assert "visual_claim_unverified" not in match_props


def test_pets_pattern_shared_prompt_is_byte_identical_across_different_patterns(pipeline):
    m1 = build_payload(
        pipeline["cancel_dir"], role="pets_pattern", pattern="Conflicting Information",
        storage_dir=pipeline["storage_dir"], payload_root=pipeline["payload_root"],
    )
    shared_1 = open(os.path.join(m1["payload_dir"], "prompt.txt"), encoding="utf-8").read()

    m2 = build_payload(
        pipeline["cancel_dir"], role="pets_pattern", pattern="Privacy Mazes",
        storage_dir=pipeline["storage_dir"], payload_root=pipeline["payload_root"],
    )
    shared_2 = open(os.path.join(m2["payload_dir"], "prompt.txt"), encoding="utf-8").read()

    assert shared_1 == shared_2  # the whole point of the prompt-caching split


def test_pets_pattern_every_pattern_in_scope_builds_successfully(pipeline):
    from journey.pets_mapping_builder import ALL_PATTERNS_V2

    for pattern in ALL_PATTERNS_V2:
        manifest = build_payload(
            pipeline["cancel_dir"], role="pets_pattern", pattern=pattern,
            storage_dir=pipeline["storage_dir"], payload_root=pipeline["payload_root"],
        )
        assert manifest["pattern"] == pattern


def test_pets_pattern_screenshot_set_is_the_union_across_all_patterns_not_scoped_to_one(pipeline):
    manifests = {}
    from journey.pets_mapping_builder import ALL_PATTERNS_V2

    for pattern in ALL_PATTERNS_V2:
        manifests[pattern] = build_payload(
            pipeline["cancel_dir"], role="pets_pattern", pattern=pattern,
            storage_dir=pipeline["storage_dir"], payload_root=pipeline["payload_root"],
        )
    step_sets = {
        pattern: {e["step_id"] for e in m["screenshot_step_mapping"]} for pattern, m in manifests.items()
    }
    first = next(iter(step_sets.values()))
    assert all(s == first for s in step_sets.values()), "screenshot set must be identical across all 8 pattern calls"


# -- reproducibility / integrity guarantees --------------------------------


def test_rebuilding_the_same_payload_produces_an_identical_checksum(pipeline):
    m1 = build_payload(
        pipeline["signup_dir"], role="attribute", attribute="asymmetry",
        storage_dir=pipeline["storage_dir"], payload_root=pipeline["payload_root"],
    )
    m2 = build_payload(
        pipeline["signup_dir"], role="attribute", attribute="asymmetry",
        storage_dir=pipeline["storage_dir"], payload_root=pipeline["payload_root"],
    )
    assert m1["checksum"]["combined"] == m2["checksum"]["combined"]
    assert set(m1["checksum"]["files"]) == set(m2["checksum"]["files"])


def test_token_estimate_is_present_and_reasonable(pipeline):
    manifest = build_payload(
        pipeline["cancel_dir"], role="triage", storage_dir=pipeline["storage_dir"], payload_root=pipeline["payload_root"]
    )
    te = manifest["token_estimate"]
    assert te["text_chars"] > 0
    assert te["estimated_tokens"] == round(te["text_chars"] / 4)
    assert te["screenshot_count"] == len(manifest["screenshot_step_mapping"])


def test_payload_builder_never_imports_anything_that_could_call_an_api():
    source = open(os.path.join(REPO_ROOT, "llm", "payload_builder.py"), encoding="utf-8").read()
    for forbidden in ("import anthropic", "from anthropic", "import requests", "urlopen", "httpx"):
        assert forbidden not in source, f"payload_builder.py must never call an API (found {forbidden!r})"


# -- CLI smoke test ----------------------------------------------------


def test_cli_builds_a_payload_and_prints_a_summary(pipeline):
    result = subprocess.run(
        [
            sys.executable, os.path.join(REPO_ROOT, "build_payload.py"),
            pipeline["signup_dir"], "--role", "attribute", "--attribute", "asymmetry",
            "--out", pipeline["payload_root"],
        ],
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "OK" in result.stdout
    assert "token_estimate" in result.stdout
    assert "checksum" in result.stdout


def test_cli_fails_cleanly_for_attribute_role_without_attribute_flag(pipeline):
    result = subprocess.run(
        [
            sys.executable, os.path.join(REPO_ROOT, "build_payload.py"),
            pipeline["signup_dir"], "--role", "attribute", "--out", pipeline["payload_root"],
        ],
        capture_output=True, text=True,
    )
    assert result.returncode != 0
    assert "FAIL" in result.stdout
