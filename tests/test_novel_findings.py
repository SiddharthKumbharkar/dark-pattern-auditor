"""journey/novel_findings.py -- see PLAN_PETS_COMPARISON.md section 11.6a.
Synthetic pattern_combinations-shaped fixtures (no real episode needed --
coordinator_pattern_combinations() only ever reads
episode["mechanism_verdict"]["entries"])."""

import csv

import pytest

from journey.novel_findings import (
    NovelFindingsError,
    extract_candidate_novel_findings,
    load_novel_findings_annotations,
    summarize_novel_findings,
    write_novel_findings_template,
)


def _episode_with_pattern_combinations(entries):
    return {"mechanism_verdict": {"entries": [{"role": "coordinator", "raw_response": {"pattern_combinations": entries}}]}}


# -- extract_candidate_novel_findings: the grounding filter --------------


def test_extract_keeps_grounded_entries():
    episode = _episode_with_pattern_combinations([
        {"ui_region": "cancel_flow", "attributes": ["asymmetry", "deception"],
         "pattern_name": "obstructed cancellation with visual steering", "description": "x"},
    ])
    findings = extract_candidate_novel_findings(episode)
    assert len(findings) == 1
    assert findings[0]["pattern_name"] == "obstructed cancellation with visual steering"
    assert findings[0]["attributes"] == ["asymmetry", "deception"]
    assert findings[0]["visual_claim_unverified"] is False


def test_extract_drops_visual_claim_unverified_entries():
    episode = _episode_with_pattern_combinations([
        {"ui_region": "r1", "attributes": ["asymmetry", "deception"], "pattern_name": "a", "description": "x",
         "visual_claim_unverified": True},
        {"ui_region": "r2", "attributes": ["complexity", "covertness"], "pattern_name": "b", "description": "y",
         "visual_claim_unverified": False},
    ])
    findings = extract_candidate_novel_findings(episode)
    assert len(findings) == 1
    assert findings[0]["pattern_name"] == "b"


def test_extract_no_coordinator_entry_returns_empty():
    assert extract_candidate_novel_findings({"mechanism_verdict": {"entries": []}}) == []


# -- write_novel_findings_template: idempotent CSV accumulation ----------


def test_write_creates_header_and_rows(tmp_path):
    path = str(tmp_path / "novel.csv")
    findings = [{"ui_region": "r1", "pattern_name": "p1", "description": "d1", "attributes": ["asymmetry", "deception"]}]
    written = write_novel_findings_template(path, "example.com", "gpt5", "episode_1", findings)
    assert written == 1
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 1
    assert rows[0]["site"] == "example.com"
    assert rows[0]["attributes"] == "asymmetry;deception"
    assert rows[0]["classification"] == ""


def test_write_is_idempotent_for_the_same_episode(tmp_path):
    path = str(tmp_path / "novel.csv")
    findings = [{"ui_region": "r1", "pattern_name": "p1", "description": "d1", "attributes": []}]
    write_novel_findings_template(path, "example.com", "gpt5", "episode_1", findings)
    written_again = write_novel_findings_template(path, "example.com", "gpt5", "episode_1", findings)
    assert written_again == 0
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 1


def test_write_accumulates_across_different_episodes(tmp_path):
    path = str(tmp_path / "novel.csv")
    findings = [{"ui_region": "r1", "pattern_name": "p1", "description": "d1", "attributes": []}]
    write_novel_findings_template(path, "example.com", "gpt5", "episode_1", findings)
    write_novel_findings_template(path, "example.com", "gpt5", "episode_2", findings)
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 2


# -- load_novel_findings_annotations: validation --------------------------


def _write_csv(tmp_path, rows):
    path = tmp_path / "annotated.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f, fieldnames=["site", "model", "episode_id", "ui_region", "pattern_name", "description",
                           "attributes", "classification", "overlaps_pattern", "annotator", "date", "notes"]
        )
        writer.writeheader()
        writer.writerows(rows)
    return str(path)


def _row(**overrides):
    base = {"site": "example.com", "model": "gpt5", "episode_id": "episode_1", "ui_region": "r1",
            "pattern_name": "p1", "description": "d1", "attributes": "", "classification": "",
            "overlaps_pattern": "", "annotator": "", "date": "", "notes": ""}
    base.update(overrides)
    return base


def test_blank_classification_is_accepted_as_unannotated(tmp_path):
    path = _write_csv(tmp_path, [_row()])
    rows = load_novel_findings_annotations(path)
    assert len(rows) == 1


def test_novel_classification_with_no_overlaps_pattern_is_accepted(tmp_path):
    path = _write_csv(tmp_path, [_row(classification="novel")])
    assert len(load_novel_findings_annotations(path)) == 1


def test_overlaps_existing_requires_overlaps_pattern(tmp_path):
    path = _write_csv(tmp_path, [_row(classification="overlaps_existing")])
    with pytest.raises(NovelFindingsError, match="overlaps_pattern is blank"):
        load_novel_findings_annotations(path)


def test_overlaps_pattern_set_without_overlaps_existing_is_rejected(tmp_path):
    path = _write_csv(tmp_path, [_row(classification="novel", overlaps_pattern="Conflicting Information")])
    with pytest.raises(NovelFindingsError, match="not 'overlaps_existing'"):
        load_novel_findings_annotations(path)


def test_unknown_classification_is_rejected(tmp_path):
    path = _write_csv(tmp_path, [_row(classification="maybe")])
    with pytest.raises(NovelFindingsError, match="must be blank or one of"):
        load_novel_findings_annotations(path)


def test_typo_overlaps_pattern_is_rejected(tmp_path):
    path = _write_csv(tmp_path, [_row(classification="overlaps_existing", overlaps_pattern="Not A Real Pattern")])
    with pytest.raises(NovelFindingsError, match="does not match any known pattern name"):
        load_novel_findings_annotations(path)


def test_valid_overlaps_existing_row_is_accepted(tmp_path):
    path = _write_csv(tmp_path, [_row(classification="overlaps_existing", overlaps_pattern="Conflicting Information")])
    assert len(load_novel_findings_annotations(path)) == 1


# -- summarize_novel_findings ----------------------------------------------


def test_summarize_counts_each_classification_and_unclassified(tmp_path):
    path = _write_csv(tmp_path, [
        _row(classification="novel"),
        _row(classification="overlaps_existing", overlaps_pattern="Conflicting Information"),
        _row(classification="overlaps_existing", overlaps_pattern="Conflicting Information"),
        _row(classification="noise"),
        _row(classification=""),
    ])
    rows = load_novel_findings_annotations(path)
    summary = summarize_novel_findings(rows)
    assert summary["novel"] == 1
    assert summary["overlaps_existing"] == 2
    assert summary["noise"] == 1
    assert summary["unclassified"] == 1
    assert summary["total"] == 5
    assert summary["by_overlaps_pattern"] == {"Conflicting Information": 2}


def test_summarize_empty_rows():
    summary = summarize_novel_findings([])
    assert summary["total"] == 0
    assert summary["by_overlaps_pattern"] == {}
