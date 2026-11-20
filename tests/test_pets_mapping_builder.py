"""journey/pets_mapping_builder.py -- the PETs-comparison pipeline's
mechanical-OR ablation and LLM-judge response validation/ingest (see
PLAN_PETS_COMPARISON.md item A). Pure-function tests for the ablation and
validators; a real recorded-episode test for the ingest path lives in
tests/test_payload_builder.py alongside the rest of the pets_family role.
"""

import json
import os

import pytest

from config.settings import Config
from journey.mechanism_verdict_ingest import IngestError
from journey.pets_mapping_builder import (
    PETS_FAMILIES,
    compute_mechanical_pattern_result,
    ingest_pets_response,
    load_pets_attribute_mapping,
    load_pets_family_definitions,
    validate_pets_evidence_pages,
    validate_pets_pattern_names,
    validate_pets_visual_claims,
)
from journey.vendor.pets_schema import DarkPatternRunResult
from recorder.interactive_v2 import InteractiveRecorderV2


def _episode(evidence=None, attributes_results=None, steps=None, outcome=None):
    return {
        "episode": {"episode_id": "ep1"},
        "steps": steps or [{"step_id": 1, "page_url_redacted": "https://example.com/privacy"}],
        "evidence": evidence or {},
        "attributes": {"results": attributes_results or []},
        "mechanism_verdict": {},
        "outcome": outcome or {},
    }


def _attr_result(attribute, verdict, confidence=0.7, evidence_pointers=None):
    return {
        "attribute": attribute, "verdict": verdict, "severity": 3 if verdict == "fires" else None,
        "confidence": confidence, "evidence_pointers": evidence_pointers or [],
        "reasoning": "x", "agent_version": "test/1.0.0", "agent_type": "code",
    }


# -- config/definitions loading ----------------------------------------------


def test_mapping_loads_all_three_families():
    mapping = load_pets_attribute_mapping()
    assert set(mapping["families"]) == set(PETS_FAMILIES)


def test_definitions_match_mapping_pattern_names_per_family():
    mapping = load_pets_attribute_mapping()
    for family in PETS_FAMILIES:
        defs = load_pets_family_definitions(family)
        assert set(defs) == set(mapping["families"][family]["patterns"])


def test_definitions_have_no_examples_field():
    # the whole point of this file -- no few-shot content, see module docstring
    for family in PETS_FAMILIES:
        for pattern_name, definition in load_pets_family_definitions(family).items():
            assert isinstance(definition, str) and definition  # just a plain string, not a dict with "examples"


# -- compute_mechanical_pattern_result ---------------------------------------


def test_every_family_produces_exactly_one_entry_per_pattern():
    episode = _episode()
    for family in PETS_FAMILIES:
        result = compute_mechanical_pattern_result(episode, family)
        expected = set(load_pets_family_definitions(family))
        assert {d["pattern_name"] for d in result["dark_patterns_detected"]} == expected


def test_result_validates_against_vendored_pydantic_model():
    episode = _episode()
    for family in PETS_FAMILIES:
        result = compute_mechanical_pattern_result(episode, family)
        DarkPatternRunResult.model_validate(result)  # raises on failure


def test_fired_attribute_drives_a_found_status():
    episode = _episode(attributes_results=[_attr_result("deception", "fires", confidence=0.9)])
    result = compute_mechanical_pattern_result(episode, "sneaking")
    match = next(d for d in result["dark_patterns_detected"] if d["pattern_name"] == "Conflicting Information")
    assert match["status"] == "found"
    assert match["matching_confidence"] == 0.9  # max among fired contributors (Decision 6)


def test_not_assessable_attribute_contributes_to_neither_max_nor_min():
    episode = _episode(attributes_results=[_attr_result("deception", "not_assessable", confidence=0.0)])
    result = compute_mechanical_pattern_result(episode, "sneaking")
    match = next(d for d in result["dark_patterns_detected"] if d["pattern_name"] == "Conflicting Information")
    assert match["status"] == "not found"
    assert match["matching_confidence"] == 0.0  # no assessed contributors at all -> the documented floor


def test_clean_no_verdict_drives_not_found_with_min_confidence():
    episode = _episode(attributes_results=[
        _attr_result("deception", "no", confidence=0.8),
        _attr_result("complexity", "no", confidence=0.5),
    ])
    result = compute_mechanical_pattern_result(episode, "obstruction")
    match = next(d for d in result["dark_patterns_detected"] if d["pattern_name"] == "Adding Steps")
    assert match["status"] == "not found"
    assert match["matching_confidence"] == 0.5  # min among assessed contributors


def test_single_submission_method_type_fires_forced_registration_and_creating_barriers():
    # the mechanical-OR's known over-firing behavior: one coarse signal
    # feeds multiple patterns identically -- see module docstring.
    episode = _episode(evidence={"submission_methods": [{"step_id": 1, "method_type": "email", "selector": "", "detail": "x"}]})
    sneaking = compute_mechanical_pattern_result(episode, "sneaking")
    obstruction = compute_mechanical_pattern_result(episode, "obstruction")
    assert next(d for d in sneaking["dark_patterns_detected"] if d["pattern_name"] == "Conflicting Information")["status"] == "found"
    assert next(d for d in obstruction["dark_patterns_detected"] if d["pattern_name"] == "Creating Barriers")["status"] == "found"


def test_two_distinct_submission_methods_is_clean():
    episode = _episode(evidence={"submission_methods": [
        {"step_id": 1, "method_type": "email", "selector": "", "detail": "x"},
        {"step_id": 1, "method_type": "webform", "selector": "", "detail": "y"},
    ]})
    result = compute_mechanical_pattern_result(episode, "obstruction")
    match = next(d for d in result["dark_patterns_detected"] if d["pattern_name"] == "Creating Barriers")
    assert match["status"] == "not found"


def test_unbuilt_signal_contributes_nothing_not_a_crash():
    # signals/link_affordance.py doesn't exist yet (step 5) -- "Hidden
    # Information" routes to it, episode.evidence has no such key at all.
    episode = _episode()
    result = compute_mechanical_pattern_result(episode, "interface_interference")
    match = next(d for d in result["dark_patterns_detected"] if d["pattern_name"] == "Hidden Information")
    assert match["status"] == "not found"
    assert match["matching_confidence"] == 0.0


def test_restriction_never_contributes_even_if_present_in_attribute_results():
    # restriction is dropped from every pattern mapping (Decision 5) --
    # even a firing restriction result must not influence anything here.
    episode = _episode(attributes_results=[_attr_result("restriction", "fires", confidence=0.95)])
    for family in PETS_FAMILIES:
        result = compute_mechanical_pattern_result(episode, family)
        assert all(d["status"] == "not found" for d in result["dark_patterns_detected"])


def test_mechanical_submission_methods_and_form_fields_attached():
    episode = _episode(evidence={
        "submission_methods": [{"step_id": 1, "method_type": "webform", "selector": "#f", "detail": "x"}],
        "forms": [{"step_id": 1, "fields": [{"selector": "#e", "field_name": "email", "field_type": "email", "requirement_status": "required"}], "account_required": False, "verification_demand_phrases": []}],
    })
    result = compute_mechanical_pattern_result(episode, "sneaking")
    assert result["observed_submission_methods"] == [{"type": "webform", "location": "#f", "details": "x"}]
    assert result["form_fields"] == [{"field_name": "email", "type": "email", "requirement_status": "required"}]
    assert result["meets_two_method_requirement"] is False


def test_mechanical_verification_issue_defaults_to_no_blocking():
    episode = _episode()
    result = compute_mechanical_pattern_result(episode, "sneaking")
    assert result["verification_issue"] == {
        "blocked": False, "block_category": "no_blocking", "blocker_message": None,
        "blocked_stage": None, "static_html_checked": None, "static_html_findings": None, "details": None,
    }


def test_mechanical_verification_issue_reflects_abandoned_reason():
    episode = _episode(outcome={"abandoned_reason": "bot-walled landing page"})
    result = compute_mechanical_pattern_result(episode, "sneaking")
    assert result["verification_issue"]["blocked"] is True
    assert result["verification_issue"]["blocker_message"] == "bot-walled landing page"


# -- validate_pets_pattern_names ----------------------------------------------


def test_validate_pattern_names_accepts_exact_match():
    response = {"dark_patterns_detected": [{"pattern_name": "Dead Ends"}, {"pattern_name": "Creating Barriers"}, {"pattern_name": "Adding Steps"}, {"pattern_name": "Privacy Mazes"}]}
    assert validate_pets_pattern_names(response, {"Dead Ends", "Creating Barriers", "Adding Steps", "Privacy Mazes"}) == []


def test_validate_pattern_names_flags_missing():
    response = {"dark_patterns_detected": [{"pattern_name": "Dead Ends"}]}
    errors = validate_pets_pattern_names(response, {"Dead Ends", "Creating Barriers"})
    assert any("missing" in e for e in errors)


def test_validate_pattern_names_flags_extra():
    response = {"dark_patterns_detected": [{"pattern_name": "Dead Ends"}, {"pattern_name": "Not A Real Pattern"}]}
    errors = validate_pets_pattern_names(response, {"Dead Ends"})
    assert any("outside this family" in e for e in errors)


def test_validate_pattern_names_flags_duplicates():
    response = {"dark_patterns_detected": [{"pattern_name": "Dead Ends"}, {"pattern_name": "Dead Ends"}]}
    errors = validate_pets_pattern_names(response, {"Dead Ends"})
    assert any("duplicate" in e for e in errors)


# -- validate_pets_evidence_pages ---------------------------------------------


def test_validate_evidence_pages_accepts_known_url():
    response = {"dark_patterns_detected": [{"evidence": [{"page_url": "https://example.com/privacy"}]}]}
    assert validate_pets_evidence_pages(response, {"https://example.com/privacy"}) == []


def test_validate_evidence_pages_rejects_fabricated_url():
    response = {"dark_patterns_detected": [{"evidence": [{"page_url": "https://example.com/made-up-page"}]}]}
    errors = validate_pets_evidence_pages(response, {"https://example.com/privacy"})
    assert len(errors) == 1
    assert "fabricated" in errors[0]


# -- validate_pets_visual_claims ----------------------------------------------


def test_visual_claim_rejected_with_no_escape_hatch():
    response = {"dark_patterns_detected": [{"evidence": [{"observed_ui_text": "the screenshot shows a large contrast between the two buttons"}]}]}
    errors = validate_pets_visual_claims(response)
    assert len(errors) == 1
    assert "no few-shot examples or visual_claim_unverified escape hatch" in errors[0]


def test_non_visual_text_passes():
    response = {"dark_patterns_detected": [{"evidence": [{"observed_ui_text": "the form requires an email field"}]}]}
    assert validate_pets_visual_claims(response) == []


# -- ingest_pets_response: real validation wiring (payload dir fixture) -----


@pytest.fixture
def payload_dir(tmp_path):
    d = tmp_path / "payload" / "ep1" / "pets_family" / "sneaking"
    d.mkdir(parents=True)
    response_schema = {
        "type": "object", "additionalProperties": False,
        "required": ["dark_patterns_detected", "verification_issue"],
        "properties": {
            "dark_patterns_detected": {"type": "array"},
            "verification_issue": {"type": ["object", "null"]},
        },
    }
    (d / "response_schema.json").write_text(json.dumps(response_schema), encoding="utf-8")
    return str(tmp_path / "payload"), str(d)


def _write_episode(tmp_path, storage_dir, episode_id="ep1"):
    """A real, fully-valid v2 episode (via InteractiveRecorderV2) --
    ingest_pets_response() calls journey.schema_migration.load_episode(),
    which enforces the full v2 shape; a hand-rolled minimal dict (see
    _episode() above, used by every pure-function test in this file)
    isn't enough for the two tests below that exercise the real ingest
    path end to end."""
    site = tmp_path / ("site_" + episode_id)
    site.mkdir()
    (site / "privacy.html").write_text("<!DOCTYPE html><html><body><h1>Privacy</h1></body></html>", encoding="utf-8")
    rec = InteractiveRecorderV2(
        storage_dir=storage_dir, episode_id=episode_id,
        site_url=(site / "privacy.html").as_uri(), site_domain="pets-mapping-test.local",
        sector="other", goal_id="ccpa_right_to_access", goal_description="pets_mapping_builder ingest test",
        operator="test-operator", config=Config(),
    )
    rec.launch(headless=True)
    try:
        rec._poll_tick()
    finally:
        rec._teardown_browser()
        rec._cleanup_raw_artifacts()
    rec.finalize()
    return rec.episode_dir


def test_ingest_rejects_fabricated_page_url(tmp_path, payload_dir):
    payload_root, _ = payload_dir
    storage_dir = str(tmp_path / "storage")
    episode_dir = _write_episode(tmp_path, storage_dir)

    response = {
        "dark_patterns_detected": [{
            "pattern_name": "Conflicting Information", "status": "found",
            "evidence": [{"page_url": "https://fabricated.example/page", "evidence_type": "ui_behavior", "raw_snippet": None, "observed_ui_text": "x", "action_taken": "x", "dynamic_outcome": "x", "example_name": None}],
            "short_rationale": "x", "matching_confidence": 0.8,
        }],
        "verification_issue": None,
    }
    response_path = tmp_path / "response.json"
    response_path.write_text(json.dumps(response), encoding="utf-8")

    with pytest.raises(IngestError) as exc_info:
        ingest_pets_response(
            episode_dir, family="sneaking", response_file=str(response_path),
            model_name="test-model", operator="test-operator",
            storage_dir=storage_dir, payload_root=payload_root,
        )
    assert any("fabricated" in e for e in exc_info.value.errors)


def test_ingest_writes_pets_comparison_json_and_meta(tmp_path, payload_dir):
    from journey.schema_migration import load_episode
    from recorder.interactive_v2 import EPISODE_FILENAME

    payload_root, _ = payload_dir
    storage_dir = str(tmp_path / "storage")
    episode_dir = _write_episode(tmp_path, storage_dir)
    real_episode = load_episode(os.path.join(episode_dir, EPISODE_FILENAME))
    real_url = real_episode["steps"][0]["page_url_redacted"]

    response = {
        "dark_patterns_detected": [
            {
                "pattern_name": name, "status": "not found",
                "evidence": [{"page_url": real_url, "evidence_type": "ui_behavior", "raw_snippet": None, "observed_ui_text": "checked", "action_taken": "checked", "dynamic_outcome": "clean", "example_name": None}],
                "short_rationale": "x", "matching_confidence": 0.7,
            }
            for name in ("Conflicting Information", "Information Without Context", "Forced Registration")
        ],
        "verification_issue": None,
    }
    response_path = tmp_path / "response.json"
    response_path.write_text(json.dumps(response), encoding="utf-8")

    result = ingest_pets_response(
        episode_dir, family="sneaking", response_file=str(response_path),
        model_name="test-model", operator="test-operator",
        storage_dir=storage_dir, payload_root=payload_root,
    )
    DarkPatternRunResult.model_validate(result)

    out_path = os.path.join(episode_dir, "pets_comparison", "sneaking.json")
    meta_path = os.path.join(episode_dir, "pets_comparison", "sneaking.meta.json")
    assert os.path.isfile(out_path)
    assert os.path.isfile(meta_path)
    meta = json.load(open(meta_path, encoding="utf-8"))
    assert meta["model_name"] == "test-model"
    assert meta["operator"] == "test-operator"

    # model was never asked for these -- mechanically attached
    assert result["observed_submission_methods"] == []
    assert result["form_fields"] == []
