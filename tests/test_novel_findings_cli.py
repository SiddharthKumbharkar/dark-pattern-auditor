"""extract_novel_findings.py / score_novel_findings.py CLIs -- see
PLAN_PETS_COMPARISON.md section 11.6a. Builds a real, schema-valid
episode via recorder.replay.replay_pets_trajectory (no live network --
a local fixture page), then injects a coordinator mechanism_verdict
entry directly (bypassing the full attribute-judging pipeline, which
this CLI pair doesn't need to exercise -- journey/novel_findings.py's
own unit tests already cover the extraction/validation/summary logic
against synthetic data)."""

import json
import os
import subprocess
import sys

from config.settings import Config
from recorder.interactive_v2 import EPISODE_FILENAME
from recorder.replay import replay_pets_trajectory

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

PAGE_HTML = "<!DOCTYPE html><html><body><h1>Home</h1></body></html>"


def _run(script, args):
    return subprocess.run(
        [sys.executable, os.path.join(REPO_ROOT, script), *args],
        capture_output=True, text=True,
    )


def _build_episode_with_coordinator_entry(tmp_path):
    site_dir = tmp_path / "site"
    site_dir.mkdir()
    (site_dir / "page1.html").write_text(PAGE_HTML, encoding="utf-8")
    trajectory = {
        "per_pass": {"sneaking": {"run_dir": None}, "interface_interference": {"run_dir": None}, "obstruction": {"run_dir": None}},
        "merged": [{"url": (site_dir / "page1.html").as_uri(), "source_label": None, "source_family": "sneaking"}],
        "warnings": [],
    }
    storage_dir = str(tmp_path / "storage")
    episode_doc = replay_pets_trajectory(
        storage_dir=storage_dir, episode_id="episode_novel_test", site_domain="novel-test.local", sector="other",
        goal_id="ccpa_right_to_access", goal_description="test", operator="tester", config=Config(),
        merged_trajectory=trajectory, pets_run_root="/fake/agent_output", pets_model="gpt-5-2025-08-07",
        headless=True, settle_seconds=0.0,
    )
    episode_path = os.path.join(storage_dir, "episode_novel_test", EPISODE_FILENAME)
    episode_doc["mechanism_verdict"] = {
        "entries": [{
            "role": "coordinator",
            "raw_response": {
                "pattern_combinations": [
                    {"ui_region": "cancel_flow", "attributes": ["asymmetry", "deception"],
                     "pattern_name": "obstructed cancellation with visual steering", "description": "x"},
                    {"ui_region": "r2", "attributes": ["complexity", "covertness"],
                     "pattern_name": "ungrounded claim", "description": "y", "visual_claim_unverified": True},
                ],
            },
        }],
    }
    with open(episode_path, "w", encoding="utf-8") as f:
        json.dump(episode_doc, f)
    return storage_dir


def test_extract_then_score_end_to_end(tmp_path):
    storage_dir = _build_episode_with_coordinator_entry(tmp_path)
    out_csv = str(tmp_path / "novel.csv")

    config_path = tmp_path / "config.yaml"
    config_path.write_text(f"output:\n  root: {storage_dir}\n", encoding="utf-8")

    extract_result = _run("extract_novel_findings.py", [
        "episode_novel_test", "--out", out_csv, "--config", str(config_path),
    ])
    assert extract_result.returncode == 0, extract_result.stderr
    assert "1 grounded candidate(s) found" in extract_result.stdout  # the visual_claim_unverified one is excluded

    with open(out_csv, newline="", encoding="utf-8") as f:
        content = f.read()
    assert "obstructed cancellation with visual steering" in content
    assert "ungrounded claim" not in content

    # Idempotent re-run -- no duplicate row.
    extract_result2 = _run("extract_novel_findings.py", [
        "episode_novel_test", "--out", out_csv, "--config", str(config_path),
    ])
    assert "0 new row(s)" in extract_result2.stdout

    # Annotate by hand (as a human would) then score.
    with open(out_csv, newline="", encoding="utf-8") as f:
        text = f.read()
    text = text.replace(
        "obstructed cancellation with visual steering,x,asymmetry;deception,,,,,",
        "obstructed cancellation with visual steering,x,asymmetry;deception,novel,,tester,2026-11-21,",
    )
    with open(out_csv, "w", encoding="utf-8") as f:
        f.write(text)

    report_path = str(tmp_path / "novel_report.json")
    score_result = _run("score_novel_findings.py", [out_csv, "--out", report_path])
    assert score_result.returncode == 0, score_result.stderr
    assert "novel:             1" in score_result.stdout

    with open(report_path, encoding="utf-8") as f:
        report = json.load(f)
    assert report["novel"] == 1
    assert report["total"] == 1


def test_score_rejects_malformed_csv_cleanly(tmp_path):
    bad_csv = tmp_path / "bad.csv"
    bad_csv.write_text(
        "site,model,episode_id,ui_region,pattern_name,description,attributes,classification,overlaps_pattern,annotator,date,notes\n"
        "a.com,gpt5,e1,r1,p1,d1,,maybe,,,,\n",
        encoding="utf-8",
    )
    result = _run("score_novel_findings.py", [str(bad_csv)])
    assert result.returncode == 1
    assert "FAIL" in result.stdout


def test_extract_help_delegates_without_crashing():
    result = _run("extract_novel_findings.py", ["--help"])
    assert result.returncode == 0


def test_score_help_delegates_without_crashing():
    result = _run("score_novel_findings.py", ["--help"])
    assert result.returncode == 0
