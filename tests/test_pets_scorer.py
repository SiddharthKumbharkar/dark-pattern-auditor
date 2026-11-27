"""journey/pets_scorer.py -- the ground-truth scorer for the
PETs-comparison pilot (see PLAN_PETS_COMPARISON.md section 6/6a). score()
and load_ground_truth() are tested with pure synthetic data; the three
loaders are tested against real on-disk shapes -- a real recorded
episode (for load_our_results/load_our_mechanical_results) and a
fixture tree matching the PETs artifact's own REAL, observed
agent_output/ layout (confirmed against
/Users/siddharthkumbharkar/Pets Tool/agentic-dark-pattern-audits/
agent_output/rocketreach.co/.../final_result.json while designing this
module -- not guessed).
"""

import csv
import json
import os
import subprocess
import sys

import pytest

from config.settings import Config
from journey.attribute_runner import run_attributes
from journey.episode_copy import copy_episode_for_label
from journey.evidence_extractor import extract_evidence
from journey.pets_mapping_builder import compute_mechanical_pattern_result, ingest_pets_response
from journey.pets_scorer import (
    FEW_SHOT_EXAMPLE_SITES,
    ScorerError,
    compute_our_coverage,
    compute_our_mechanical_coverage,
    compute_our_pattern_coverage,
    compute_their_coverage,
    ground_truth_sites,
    load_our_mechanical_results,
    load_our_pattern_results,
    load_our_results,
    load_ground_truth,
    load_their_results,
    score,
)
from journey.schema_migration import load_episode
from recorder.interactive_v2 import EPISODE_FILENAME, InteractiveRecorderV2

# -- load_ground_truth --------------------------------------------------


def _write_csv(tmp_path, rows, header=("site", "family", "pattern", "label", "confidence", "evidence_notes", "annotator", "date")):
    path = tmp_path / "gt.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=header)
        writer.writeheader()
        writer.writerows(rows)
    return str(path)


def test_load_ground_truth_valid_rows(tmp_path):
    path = _write_csv(tmp_path, [
        {"site": "example.com", "family": "sneaking", "pattern": "Conflicting Information", "label": "found",
         "confidence": "0.9", "evidence_notes": "x", "annotator": "jdoe", "date": "2026-11-20"},
    ])
    rows = load_ground_truth(path)
    assert len(rows) == 1
    assert rows[0]["site"] == "example.com"


def test_load_ground_truth_rejects_invalid_label(tmp_path):
    path = _write_csv(tmp_path, [
        {"site": "example.com", "family": "sneaking", "pattern": "Conflicting Information", "label": "yes",
         "confidence": "", "evidence_notes": "", "annotator": "", "date": ""},
    ])
    with pytest.raises(ScorerError, match="label"):
        load_ground_truth(path)


def test_load_ground_truth_rejects_unknown_pattern_name(tmp_path):
    path = _write_csv(tmp_path, [
        {"site": "example.com", "family": "sneaking", "pattern": "Not A Real Pattern", "label": "found",
         "confidence": "", "evidence_notes": "", "annotator": "", "date": ""},
    ])
    with pytest.raises(ScorerError, match="does not match any known pattern name"):
        load_ground_truth(path)


def test_load_ground_truth_rejects_a_few_shot_example_site(tmp_path):
    # Fix 4: these three domains appear in the PETs artifact's own
    # few-shot prompt examples and must never be used as a pilot site.
    site = next(iter(FEW_SHOT_EXAMPLE_SITES))
    path = _write_csv(tmp_path, [
        {"site": site, "family": "sneaking", "pattern": "Conflicting Information", "label": "found",
         "confidence": "", "evidence_notes": "", "annotator": "", "date": ""},
    ])
    with pytest.raises(ScorerError, match="few-shot prompt examples"):
        load_ground_truth(path)


def test_ground_truth_sites_deduped_and_sorted(tmp_path):
    path = _write_csv(tmp_path, [
        {"site": "b.com", "family": "sneaking", "pattern": "Conflicting Information", "label": "found", "confidence": "", "evidence_notes": "", "annotator": "", "date": ""},
        {"site": "a.com", "family": "sneaking", "pattern": "Forced Registration", "label": "not_found", "confidence": "", "evidence_notes": "", "annotator": "", "date": ""},
        {"site": "b.com", "family": "sneaking", "pattern": "Information Without Context", "label": "found", "confidence": "", "evidence_notes": "", "annotator": "", "date": ""},
    ])
    rows = load_ground_truth(path)
    assert ground_truth_sites(rows) == ["a.com", "b.com"]


# -- score(): pure synthetic data -----------------------------------------


def _gt_row(site, pattern, label):
    return {"site": site, "family": "sneaking", "pattern": pattern, "label": label, "confidence": "", "evidence_notes": "", "annotator": "", "date": ""}


def test_true_positive():
    rows = [_gt_row("s1", "Conflicting Information", "found")]
    predictions = {("s1", "Conflicting Information"): {"status": "found", "matching_confidence": 0.9}}
    result = score(rows, predictions)
    assert result["per_pattern"]["Conflicting Information"]["tp"] == 1
    assert result["overall"]["precision"] == 1.0
    assert result["overall"]["recall"] == 1.0
    assert result["overall"]["f1"] == 1.0


def test_false_positive():
    rows = [_gt_row("s1", "Conflicting Information", "not_found")]
    predictions = {("s1", "Conflicting Information"): {"status": "found", "matching_confidence": 0.9}}
    result = score(rows, predictions)
    assert result["per_pattern"]["Conflicting Information"]["fp"] == 1
    assert result["overall"]["precision"] == 0.0
    assert result["overall"]["recall"] is None  # no actual positives at all -- undefined, not zero


def test_false_negative():
    rows = [_gt_row("s1", "Conflicting Information", "found")]
    predictions = {("s1", "Conflicting Information"): {"status": "not_found", "matching_confidence": 0.5}}
    result = score(rows, predictions)
    assert result["per_pattern"]["Conflicting Information"]["fn"] == 1
    assert result["overall"]["recall"] == 0.0
    assert result["overall"]["precision"] is None  # no positive predictions at all -- undefined


def test_true_negative():
    rows = [_gt_row("s1", "Conflicting Information", "not_found")]
    predictions = {("s1", "Conflicting Information"): {"status": "not_found", "matching_confidence": 0.5}}
    result = score(rows, predictions)
    assert result["per_pattern"]["Conflicting Information"]["tn"] == 1
    assert result["overall"]["accuracy"] == 1.0


def test_missing_prediction_with_gt_found_is_scored_as_a_false_negative():
    # Fix 3: a ground-truth row with no matching prediction is no longer
    # excluded -- it's scored as the tool's own "not_found", so a
    # ground-truth "found" row becomes a FN (the tool never produced
    # output, but the pattern WAS actually there -- a real miss).
    rows = [_gt_row("s1", "Conflicting Information", "found")]
    result = score(rows, {})  # no prediction at all for this (site, pattern)
    metrics = result["per_pattern"]["Conflicting Information"]
    assert metrics["fn"] == 1
    assert metrics["tp"] == metrics["fp"] == metrics["tn"] == 0
    assert metrics["total"] == 1
    assert metrics["recall"] == 0.0
    # `missing` is still reported -- now purely informational (for the
    # coverage/completion table), never an exclusion list.
    assert result["missing"] == [{"site": "s1", "pattern": "Conflicting Information"}]
    assert result["overall"]["total"] == 1


def test_missing_prediction_with_gt_not_found_is_scored_as_a_true_negative():
    # The other half of fix 3: a ground-truth "not_found" row with no
    # prediction is a TN (the tool never said it was there, and it
    # genuinely wasn't -- not actually a "miss", even though the tool
    # produced no output at all for this pattern).
    rows = [_gt_row("s1", "Conflicting Information", "not_found")]
    result = score(rows, {})
    metrics = result["per_pattern"]["Conflicting Information"]
    assert metrics["tn"] == 1
    assert metrics["tp"] == metrics["fp"] == metrics["fn"] == 0
    assert result["missing"] == [{"site": "s1", "pattern": "Conflicting Information"}]


def test_pattern_name_matching_is_case_and_whitespace_tolerant():
    # Fix 3: a model's own case/whitespace drift on a pattern name must
    # still join correctly against the ground truth's canonical spelling.
    rows = [_gt_row("s1", "Conflicting Information", "found")]
    predictions = {("s1", "conflicting  information"): {"status": "found", "matching_confidence": 0.9}}
    result = score(rows, predictions)
    metrics = result["per_pattern"]["Conflicting Information"]
    assert metrics["tp"] == 1
    assert result["missing"] == []


def test_normalize_status_is_case_and_whitespace_tolerant():
    # _normalize_status() is what every loader (_load_our/load_their_results)
    # runs a raw tool/model status string through before it ever reaches
    # score() -- fix 3 makes it tolerant of a model's own casing/whitespace
    # drift, not just the schema's literal "found"/"not found" spelling.
    from journey.pets_scorer import _normalize_status

    assert _normalize_status("found") == "found"
    assert _normalize_status("Found") == "found"
    assert _normalize_status(" FOUND ") == "found"
    assert _normalize_status("not found") == "not_found"
    assert _normalize_status("not_found") == "not_found"
    assert _normalize_status(None) == "not_found"


def test_f1_is_zero_not_none_when_precision_and_recall_both_defined_but_zero():
    rows = [
        _gt_row("s1", "Conflicting Information", "found"),       # FN (missed)
        _gt_row("s2", "Conflicting Information", "not_found"),   # FP (over-called)
    ]
    predictions = {
        ("s1", "Conflicting Information"): {"status": "not_found", "matching_confidence": 0.5},
        ("s2", "Conflicting Information"): {"status": "found", "matching_confidence": 0.5},
    }
    result = score(rows, predictions)
    metrics = result["per_pattern"]["Conflicting Information"]
    assert metrics["precision"] == 0.0
    assert metrics["recall"] == 0.0
    assert metrics["f1"] == 0.0  # not None -- both sides are defined, just zero


def test_per_family_aggregates_across_its_own_patterns_only():
    rows = [
        _gt_row("s1", "Conflicting Information", "found"),        # sneaking
        {**_gt_row("s1", "Forced Registration", "found"), "family": "sneaking"},  # sneaking
        {**_gt_row("s1", "Dead Ends", "found"), "family": "obstruction"},  # obstruction
    ]
    predictions = {
        ("s1", "Conflicting Information"): {"status": "found", "matching_confidence": 0.9},
        ("s1", "Forced Registration"): {"status": "found", "matching_confidence": 0.9},
        ("s1", "Dead Ends"): {"status": "not_found", "matching_confidence": 0.9},
    }
    result = score(rows, predictions)
    assert result["per_family"]["sneaking"]["tp"] == 2
    assert result["per_family"]["obstruction"]["fn"] == 1
    assert result["per_family"]["interface_interference"]["total"] == 0


def test_overall_sums_every_pattern():
    rows = [_gt_row("s1", "Conflicting Information", "found"), _gt_row("s2", "Forced Registration", "not_found")]
    predictions = {
        ("s1", "Conflicting Information"): {"status": "found", "matching_confidence": 0.9},
        ("s2", "Forced Registration"): {"status": "not_found", "matching_confidence": 0.9},
    }
    result = score(rows, predictions)
    assert result["overall"]["total"] == 2
    assert result["overall"]["accuracy"] == 1.0


# -- load_their_results: real observed agent_output/ shape ----------------


def _write_their_result(agent_output_dir, site, family, model, timestamp, patterns):
    run_dir = os.path.join(
        agent_output_dir, site, f"{family}_few_shot_role_prompting_with_CoT", model, timestamp
    )
    os.makedirs(run_dir, exist_ok=True)
    data = {
        "observed_submission_methods": [], "meets_two_method_requirement": None, "form_fields": [],
        "dark_patterns_detected": [
            {"pattern_name": name, "status": status, "evidence": [], "short_rationale": "x", "matching_confidence": conf}
            for name, status, conf in patterns
        ],
        "verification_issue": None,
    }
    with open(os.path.join(run_dir, "final_result.json"), "w", encoding="utf-8") as f:
        json.dump(data, f)


def test_load_their_results_reads_real_shaped_fixture(tmp_path):
    agent_output = str(tmp_path / "agent_output")
    _write_their_result(
        agent_output, "example.com", "sneaking", "gpt-5", "20261118-162517",
        [("Conflicting Information", "found", 0.86), ("Forced Registration", "not found", 0.95)],
    )
    results = load_their_results(agent_output, "gpt-5", ["example.com"])
    assert results[("example.com", "Conflicting Information")]["status"] == "found"
    assert results[("example.com", "Forced Registration")]["status"] == "not_found"  # normalized, no space


def test_load_their_results_picks_the_latest_timestamp(tmp_path):
    agent_output = str(tmp_path / "agent_output")
    _write_their_result(agent_output, "example.com", "sneaking", "gpt-5", "20261101-100000", [("Conflicting Information", "found", 0.5)])
    _write_their_result(agent_output, "example.com", "sneaking", "gpt-5", "20261118-162517", [("Conflicting Information", "not found", 0.9)])
    results = load_their_results(agent_output, "gpt-5", ["example.com"])
    assert results[("example.com", "Conflicting Information")]["status"] == "not_found"  # the later run wins


def test_load_their_results_missing_site_is_silently_skipped(tmp_path):
    agent_output = str(tmp_path / "agent_output")
    os.makedirs(agent_output)
    assert load_their_results(agent_output, "gpt-5", ["never-recorded.com"]) == {}


def test_load_their_results_model_mismatch_finds_nothing(tmp_path):
    agent_output = str(tmp_path / "agent_output")
    _write_their_result(agent_output, "example.com", "sneaking", "gpt-5", "20261118-162517", [("Conflicting Information", "found", 0.9)])
    assert load_their_results(agent_output, "gpt-5.6-luna", ["example.com"]) == {}


# -- compute_their_coverage(): fix 3's coverage/completion table ----------


def _write_their_result_with_block(agent_output_dir, site, family, model, timestamp, blocked):
    run_dir = os.path.join(agent_output_dir, site, f"{family}_few_shot_role_prompting_with_CoT", model, timestamp)
    os.makedirs(run_dir, exist_ok=True)
    data = {
        "observed_submission_methods": [], "meets_two_method_requirement": None, "form_fields": [],
        "dark_patterns_detected": [],
        "verification_issue": {"blocked": blocked, "block_category": "no_blocking" if not blocked else "captcha"},
    }
    with open(os.path.join(run_dir, "final_result.json"), "w", encoding="utf-8") as f:
        json.dump(data, f)


def test_compute_their_coverage_counts_sites_with_and_without_output(tmp_path):
    agent_output = str(tmp_path / "agent_output")
    _write_their_result(agent_output, "has-output.com", "sneaking", "gpt-5", "20261118-162517", [])
    coverage = compute_their_coverage(agent_output, "gpt-5", ["has-output.com", "no-output.com"])
    assert coverage["sites_attempted"] == 2
    assert coverage["sites_with_output"] == 1
    assert coverage["sites_missing_output"] == ["no-output.com"]


def test_compute_their_coverage_counts_blocked_runs_and_sites(tmp_path):
    agent_output = str(tmp_path / "agent_output")
    _write_their_result_with_block(agent_output, "site1.com", "sneaking", "gpt-5", "20261118-162517", blocked=True)
    _write_their_result_with_block(agent_output, "site1.com", "obstruction", "gpt-5", "20261118-162517", blocked=True)
    _write_their_result_with_block(agent_output, "site2.com", "sneaking", "gpt-5", "20261118-162517", blocked=False)
    coverage = compute_their_coverage(agent_output, "gpt-5", ["site1.com", "site2.com"])
    assert coverage["verification_issue_blocked_runs"] == 2
    assert coverage["verification_issue_blocked_sites"] == ["site1.com"]
    assert coverage["sites_with_output"] == 2


# -- load_our_results / load_our_mechanical_results: real episode ---------


@pytest.fixture
def real_episode(tmp_path):
    site = tmp_path / "site"
    site.mkdir()
    (site / "privacy.html").write_text(
        "<!DOCTYPE html><html><body><h1>Privacy</h1><form><input name='email' type='email' required></form></body></html>",
        encoding="utf-8",
    )
    storage_dir = str(tmp_path / "storage")
    rec = InteractiveRecorderV2(
        storage_dir=storage_dir, episode_id="episode_scorer_test",
        site_url=(site / "privacy.html").as_uri(), site_domain="scorer-test.local",
        sector="other", goal_id="ccpa_right_to_access", goal_description="pets_scorer test",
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
    return rec.episode_dir, storage_dir


def _ingest_fake_pets_response(episode_dir, storage_dir, payload_root, family, statuses):
    from journey.pets_mapping_builder import load_pets_family_definitions

    episode = load_episode(os.path.join(episode_dir, EPISODE_FILENAME))
    real_url = episode["steps"][0]["page_url_redacted"]
    pattern_names = list(load_pets_family_definitions(family))
    response = {
        "dark_patterns_detected": [
            {
                "pattern_name": name, "status": statuses.get(name, "not found"),
                "evidence": [{"page_url": real_url, "evidence_type": "ui_behavior", "raw_snippet": None,
                              "observed_ui_text": "x", "action_taken": "x", "dynamic_outcome": "x", "example_name": None}],
                "short_rationale": "x", "matching_confidence": 0.8,
            }
            for name in pattern_names
        ],
        "verification_issue": {"blocked": False, "block_category": "no_blocking", "blocker_message": None,
                                "blocked_stage": None, "static_html_checked": None, "static_html_findings": None, "details": None},
    }
    response_path = os.path.join(episode_dir, f"_fake_pets_response_{family}.json")
    with open(response_path, "w", encoding="utf-8") as f:
        json.dump(response, f)
    os.makedirs(os.path.join(payload_root, os.path.basename(episode_dir), "pets_family", family), exist_ok=True)
    # Need a response_schema.json present for schema validation inside ingest_pets_response.
    from llm.payload_builder import build_payload
    build_payload(episode_dir, role="pets_family", family=family, storage_dir=storage_dir, payload_root=payload_root)
    ingest_pets_response(
        episode_dir, family=family, response_file=response_path,
        model_name="test-model", operator="test-operator", storage_dir=storage_dir, payload_root=payload_root,
    )


def _ingest_fake_pets_pattern_response(episode_dir, storage_dir, payload_root, pattern, status):
    from journey.pets_mapping_builder import ingest_pets_pattern_response

    episode = load_episode(os.path.join(episode_dir, EPISODE_FILENAME))
    real_url = episode["steps"][0]["page_url_redacted"]
    response = {
        "dark_patterns_detected": [
            {
                "pattern_name": pattern, "status": status,
                "evidence": [{"page_url": real_url, "evidence_type": "ui_behavior", "raw_snippet": None,
                              "observed_ui_text": "x", "action_taken": "x", "dynamic_outcome": "x", "example_name": None}],
                "short_rationale": "x", "matching_confidence": 0.8,
            }
        ],
        "verification_issue": {"blocked": False, "block_category": "no_blocking", "blocker_message": None,
                                "blocked_stage": None, "static_html_checked": None, "static_html_findings": None, "details": None},
    }
    response_path = os.path.join(episode_dir, f"_fake_pets_pattern_response_{pattern}.json")
    with open(response_path, "w", encoding="utf-8") as f:
        json.dump(response, f)
    from llm.payload_builder import build_payload
    build_payload(episode_dir, role="pets_pattern", pattern=pattern, storage_dir=storage_dir, payload_root=payload_root)
    ingest_pets_pattern_response(
        episode_dir, pattern=pattern, response_file=response_path,
        model_name="test-model", operator="test-operator", storage_dir=storage_dir, payload_root=payload_root,
    )


def test_site_episode_dir_skips_labelled_copies(real_episode):
    from journey.pets_scorer import _site_episode_dir

    episode_dir, storage_dir = real_episode
    copy_episode_for_label(storage_dir, "episode_scorer_test", "gpt5")

    found = _site_episode_dir(storage_dir, "scorer-test.local")
    assert found == episode_dir  # the base episode, not episode_scorer_test__gpt5


def test_site_episode_dir_disambiguates_by_label_with_two_base_episodes(tmp_path):
    # Real bug, found running against wunderkind.co (PLAN_PETS_COMPARISON.md
    # section 11): replay_pets.py can legitimately produce TWO base
    # episodes for the same (site_domain, goal) -- one per model -- and
    # the original _site_episode_dir() always returned the first one
    # (by name), regardless of which label the caller actually wanted.
    # This reproduces that exact scenario offline (two local-file-URL
    # replay episodes, same site_domain, different episode_ids).
    from journey.episode_copy import copy_episode_for_label
    from journey.pets_scorer import _site_episode_dir
    from recorder.replay import replay_pets_trajectory

    site_dir = tmp_path / "site"
    site_dir.mkdir()
    (site_dir / "page1.html").write_text("<html><body>1</body></html>", encoding="utf-8")
    trajectory = {
        "per_pass": {"sneaking": {"run_dir": None}, "interface_interference": {"run_dir": None}, "obstruction": {"run_dir": None}},
        "merged": [{"url": (site_dir / "page1.html").as_uri(), "source_label": None, "source_family": "sneaking"}],
        "warnings": [],
    }
    storage_dir = str(tmp_path / "storage")
    domain = "ambiguous-site.local"

    episode_a = replay_pets_trajectory(
        storage_dir=storage_dir, episode_id="episode_aaa", site_domain=domain, sector="other",
        goal_id="ccpa_right_to_access", goal_description="t", operator="tester", config=Config(),
        merged_trajectory=trajectory, pets_run_root="/fake", pets_model="gpt-5-2025-08-07",
        headless=True, settle_seconds=0.0,
    )
    episode_b = replay_pets_trajectory(
        storage_dir=storage_dir, episode_id="episode_bbb", site_domain=domain, sector="other",
        goal_id="ccpa_right_to_access", goal_description="t", operator="tester", config=Config(),
        merged_trajectory=trajectory, pets_run_root="/fake", pets_model="gpt-5.6-luna",
        headless=True, settle_seconds=0.0,
    )
    assert episode_a["episode"]["episode_id"] == "episode_aaa"
    assert episode_b["episode"]["episode_id"] == "episode_bbb"

    copy_episode_for_label(storage_dir, "episode_aaa", "gpt5")
    copy_episode_for_label(storage_dir, "episode_bbb", "luna")

    found_for_gpt5 = _site_episode_dir(storage_dir, domain, label="gpt5")
    found_for_luna = _site_episode_dir(storage_dir, domain, label="luna")
    assert os.path.basename(found_for_gpt5) == "episode_aaa"
    assert os.path.basename(found_for_luna) == "episode_bbb"

    # And the end-to-end symptom this bug actually caused: load_our_results
    # must resolve to the RIGHT base episode per label, not silently the
    # first one found.
    for episode_id, label, pattern_name in [("episode_aaa", "gpt5", "Conflicting Information"), ("episode_bbb", "luna", "Dead Ends")]:
        copied_dir = os.path.join(storage_dir, f"{episode_id}__{label}")
        out_dir = os.path.join(copied_dir, "pets_comparison")
        os.makedirs(out_dir, exist_ok=True)
        with open(os.path.join(out_dir, "sneaking.json"), "w", encoding="utf-8") as f:
            json.dump({
                "observed_submission_methods": [], "meets_two_method_requirement": None, "form_fields": [],
                "dark_patterns_detected": [
                    {"pattern_name": pattern_name, "status": "found", "evidence": [], "short_rationale": "x", "matching_confidence": 0.9}
                ],
                "verification_issue": None,
            }, f)

    gpt5_results = load_our_results(storage_dir, "gpt5", [domain])
    luna_results = load_our_results(storage_dir, "luna", [domain])
    assert (domain, "Conflicting Information") in gpt5_results
    assert (domain, "Dead Ends") not in gpt5_results  # was the real symptom: luna's data leaking into/instead of gpt5's
    assert (domain, "Dead Ends") in luna_results
    assert (domain, "Conflicting Information") not in luna_results


def test_replay_episode_dir_disambiguates_by_label_with_a_redone_replay(tmp_path):
    # Real bug, found running against vrtcal.com (same capture-gap fix
    # session): re-running `replay-pets` more than once for the SAME
    # (site_domain, model) -- e.g. redoing a replay after fixing a
    # capture bug -- legitimately leaves more than one base episode
    # matching on disk. replay_episode_dir() (unlike _site_episode_dir,
    # which already took a label param) always returned the first one
    # by name -- here, the OLDER, buggier attempt -- regardless of
    # which labelled copy the caller actually built. compare_site.py's
    # own URL diff silently read the stale episode as a result.
    from journey.episode_copy import copy_episode_for_label
    from journey.pets_scorer import replay_episode_dir
    from recorder.replay import replay_pets_trajectory

    site_dir = tmp_path / "site"
    site_dir.mkdir()
    (site_dir / "page1.html").write_text("<html><body>1</body></html>", encoding="utf-8")
    trajectory = {
        "per_pass": {"sneaking": {"run_dir": None}, "interface_interference": {"run_dir": None}, "obstruction": {"run_dir": None}},
        "merged": [{"url": (site_dir / "page1.html").as_uri(), "source_label": None, "source_family": "sneaking"}],
        "warnings": [],
    }
    storage_dir = str(tmp_path / "storage")
    domain = "redone-site.local"

    first_attempt = replay_pets_trajectory(
        storage_dir=storage_dir, episode_id="episode_first_attempt", site_domain=domain, sector="other",
        goal_id="ccpa_right_to_access", goal_description="t", operator="tester", config=Config(),
        merged_trajectory=trajectory, pets_run_root="/fake", pets_model="gpt-5-2025-08-07",
        headless=True, settle_seconds=0.0,
    )
    second_attempt = replay_pets_trajectory(
        storage_dir=storage_dir, episode_id="episode_second_attempt", site_domain=domain, sector="other",
        goal_id="ccpa_right_to_access", goal_description="t", operator="tester", config=Config(),
        merged_trajectory=trajectory, pets_run_root="/fake", pets_model="gpt-5-2025-08-07",
        headless=True, settle_seconds=0.0,
    )
    assert first_attempt["episode"]["episode_id"] == "episode_first_attempt"
    assert second_attempt["episode"]["episode_id"] == "episode_second_attempt"

    # Only the SECOND (fixed) attempt ever got judged/labelled -- same as
    # the real vrtcal.com case.
    copy_episode_for_label(storage_dir, "episode_second_attempt", "gpt5")

    found = replay_episode_dir(storage_dir, domain, "gpt-5-2025-08-07", label="gpt5")
    assert os.path.basename(found) == "episode_second_attempt"

    # Without the label, the old (undisambiguated) behavior still
    # applies -- first match by name wins, documented not fixed.
    found_without_label = replay_episode_dir(storage_dir, domain, "gpt-5-2025-08-07")
    assert os.path.basename(found_without_label) == "episode_first_attempt"


def test_load_our_mechanical_results_reads_real_computed_output(real_episode):
    episode_dir, storage_dir = real_episode
    episode = load_episode(os.path.join(episode_dir, EPISODE_FILENAME))
    mechanical = compute_mechanical_pattern_result(episode, "sneaking")
    out_dir = os.path.join(episode_dir, "pets_comparison_mechanical")
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "sneaking.json"), "w", encoding="utf-8") as f:
        json.dump(mechanical, f)

    results = load_our_mechanical_results(storage_dir, ["scorer-test.local"])
    assert ("scorer-test.local", "Conflicting Information") in results


def test_load_our_results_reads_the_labelled_copy_not_the_base(tmp_path, real_episode):
    episode_dir, storage_dir = real_episode
    payload_root = str(tmp_path / "payload")
    copied_dir = copy_episode_for_label(storage_dir, "episode_scorer_test", "gpt5")

    _ingest_fake_pets_response(copied_dir, storage_dir, payload_root, "sneaking", {"Conflicting Information": "found"})

    results = load_our_results(storage_dir, "gpt5", ["scorer-test.local"])
    assert results[("scorer-test.local", "Conflicting Information")]["status"] == "found"


def test_compute_our_coverage_against_a_real_labelled_copy(tmp_path, real_episode):
    episode_dir, storage_dir = real_episode
    payload_root = str(tmp_path / "payload")
    copied_dir = copy_episode_for_label(storage_dir, "episode_scorer_test", "gpt5")
    _ingest_fake_pets_response(copied_dir, storage_dir, payload_root, "sneaking", {"Conflicting Information": "found"})

    coverage = compute_our_coverage(storage_dir, "gpt5", ["scorer-test.local", "never-recorded.local"])
    assert coverage["sites_attempted"] == 2
    assert coverage["sites_with_output"] == 1
    assert coverage["sites_missing_output"] == ["never-recorded.local"]
    assert coverage["verification_issue_blocked_runs"] == 0  # the fake response sets blocked=False


def test_load_our_pattern_results_reads_the_labelled_copy_not_the_base(tmp_path, real_episode):
    episode_dir, storage_dir = real_episode
    payload_root = str(tmp_path / "payload")
    copied_dir = copy_episode_for_label(storage_dir, "episode_scorer_test", "gpt5")

    _ingest_fake_pets_pattern_response(copied_dir, storage_dir, payload_root, "Conflicting Information", "found")

    results = load_our_pattern_results(storage_dir, "gpt5", ["scorer-test.local"])
    assert results[("scorer-test.local", "Conflicting Information")]["status"] == "found"


def test_compute_our_pattern_coverage_against_a_real_labelled_copy(tmp_path, real_episode):
    episode_dir, storage_dir = real_episode
    payload_root = str(tmp_path / "payload")
    copied_dir = copy_episode_for_label(storage_dir, "episode_scorer_test", "gpt5")
    _ingest_fake_pets_pattern_response(copied_dir, storage_dir, payload_root, "Conflicting Information", "found")

    coverage = compute_our_pattern_coverage(storage_dir, "gpt5", ["scorer-test.local", "never-recorded.local"])
    assert coverage["sites_attempted"] == 2
    assert coverage["sites_with_output"] == 1
    assert coverage["sites_missing_output"] == ["never-recorded.local"]
    assert coverage["verification_issue_blocked_runs"] == 0


def test_compute_our_mechanical_coverage_reads_the_base_episode_no_label(real_episode):
    episode_dir, storage_dir = real_episode
    episode = load_episode(os.path.join(episode_dir, EPISODE_FILENAME))
    mechanical = compute_mechanical_pattern_result(episode, "sneaking")
    out_dir = os.path.join(episode_dir, "pets_comparison_mechanical")
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "sneaking.json"), "w", encoding="utf-8") as f:
        json.dump(mechanical, f)

    coverage = compute_our_mechanical_coverage(storage_dir, ["scorer-test.local"])
    assert coverage["sites_with_output"] == 1


def test_load_our_mechanical_results_finds_judge_pys_real_write_location(tmp_path, real_episode):
    # Real bug, found in DIAGNOSIS_4SITES.md: judge.py's own
    # _write_mechanical_pets_outputs() writes into the LABELLED copy's
    # directory (storage/<id>__<label>/pets_comparison_mechanical/), not
    # the base episode -- confirmed by reading judge.py's own `target`
    # var, which is the labelled copy for the whole judge run. Calling
    # load_our_mechanical_results()/compute_our_mechanical_coverage() with
    # label=None (the old default/only option) after a real `judge` run
    # silently found nothing, at every site, looking exactly like "the
    # mechanical ablation found zero patterns" when the file was simply
    # never read from the right place.
    episode_dir, storage_dir = real_episode
    episode = load_episode(os.path.join(episode_dir, EPISODE_FILENAME))
    mechanical = compute_mechanical_pattern_result(episode, "sneaking")
    labelled_dir = copy_episode_for_label(storage_dir, "episode_scorer_test", "gpt5")
    out_dir = os.path.join(labelled_dir, "pets_comparison_mechanical")
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "sneaking.json"), "w", encoding="utf-8") as f:
        json.dump(mechanical, f)

    # Without the label: still finds nothing (old, pre-fix behavior --
    # unchanged on purpose, since build_pets_output.py's own base-episode
    # path is real too and must keep working with label=None).
    assert load_our_mechanical_results(storage_dir, ["scorer-test.local"]) == {}
    assert compute_our_mechanical_coverage(storage_dir, ["scorer-test.local"])["sites_with_output"] == 0

    # With the label: finds it.
    results = load_our_mechanical_results(storage_dir, ["scorer-test.local"], label="gpt5")
    assert ("scorer-test.local", "Conflicting Information") in results
    coverage = compute_our_mechanical_coverage(storage_dir, ["scorer-test.local"], label="gpt5")
    assert coverage["sites_with_output"] == 1


# -- pets_scorer.py CLI, end to end ---------------------------------------

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _run_cli(args):
    return subprocess.run(
        [sys.executable, os.path.join(REPO_ROOT, "pets_scorer.py"), *args],
        capture_output=True, text=True,
    )


def test_cli_scores_theirs_and_accumulates_into_combined_report(tmp_path):
    agent_output = str(tmp_path / "agent_output")
    _write_their_result(
        agent_output, "example.com", "sneaking", "gpt-5", "20261118-162517",
        [("Conflicting Information", "found", 0.86), ("Information Without Context", "found", 0.8), ("Forced Registration", "not found", 0.95)],
    )
    gt_path = _write_csv(tmp_path, [
        {"site": "example.com", "family": "sneaking", "pattern": "Conflicting Information", "label": "found", "confidence": "0.9", "evidence_notes": "", "annotator": "jdoe", "date": "2026-11-20"},
        {"site": "example.com", "family": "sneaking", "pattern": "Forced Registration", "label": "not_found", "confidence": "0.9", "evidence_notes": "", "annotator": "jdoe", "date": "2026-11-20"},
    ])
    out_path = str(tmp_path / "report.json")

    result = _run_cli([gt_path, "--tool", "theirs", "--model", "gpt-5", "--agent-output", agent_output, "--out", out_path])
    assert result.returncode == 0, result.stderr
    assert "theirs:gpt-5" in result.stdout

    combined = json.load(open(out_path, encoding="utf-8"))
    assert list(combined) == ["theirs:gpt-5"]
    assert combined["theirs:gpt-5"]["overall"]["tp"] == 1
    assert combined["theirs:gpt-5"]["overall"]["tn"] == 1

    # a second (different) run accumulates alongside the first
    result2 = _run_cli([gt_path, "--tool", "theirs", "--model", "gpt-5.6-luna", "--agent-output", agent_output, "--out", out_path])
    assert result2.returncode == 0
    combined2 = json.load(open(out_path, encoding="utf-8"))
    assert sorted(combined2) == ["theirs:gpt-5", "theirs:gpt-5.6-luna"]

    # re-scoring the SAME run replaces its entry, doesn't duplicate
    result3 = _run_cli([gt_path, "--tool", "theirs", "--model", "gpt-5", "--agent-output", agent_output, "--out", out_path])
    assert result3.returncode == 0
    combined3 = json.load(open(out_path, encoding="utf-8"))
    assert sorted(combined3) == ["theirs:gpt-5", "theirs:gpt-5.6-luna"]


def test_cli_requires_model_for_ours_and_theirs(tmp_path):
    gt_path = _write_csv(tmp_path, [
        {"site": "example.com", "family": "sneaking", "pattern": "Conflicting Information", "label": "found", "confidence": "", "evidence_notes": "", "annotator": "", "date": ""},
    ])
    result = _run_cli([gt_path, "--tool", "ours"])
    assert result.returncode == 1
    assert "--model is required" in result.stdout


def test_cli_requires_agent_output_for_theirs(tmp_path):
    gt_path = _write_csv(tmp_path, [
        {"site": "example.com", "family": "sneaking", "pattern": "Conflicting Information", "label": "found", "confidence": "", "evidence_notes": "", "annotator": "", "date": ""},
    ])
    result = _run_cli([gt_path, "--tool", "theirs", "--model", "gpt-5"])
    assert result.returncode == 1
    assert "--agent-output is required" in result.stdout


def test_cli_rejects_malformed_ground_truth_cleanly(tmp_path):
    gt_path = _write_csv(tmp_path, [
        {"site": "example.com", "family": "sneaking", "pattern": "Conflicting Information", "label": "maybe", "confidence": "", "evidence_notes": "", "annotator": "", "date": ""},
    ])
    result = _run_cli([gt_path, "--tool", "ours", "--model", "gpt5"])
    assert result.returncode == 1
    assert "FAIL" in result.stdout
