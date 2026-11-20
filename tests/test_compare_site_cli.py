"""compare_site.py -- see PLAN_PETS_COMPARISON.md section 11, section 6.
Fully offline: builds its own tiny local-file-URL "agent_output" fixture
(not the committed real rocketreach.co one, which has real
https://rocketreach.co URLs that recorder/replay.py must not actually
navigate to in a test) and a real replay episode via
recorder.replay.replay_pets_trajectory against local fixture pages, then
drives compare_site.py's CLI as a real subprocess against both.
"""

import csv
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

import pytest

from config.settings import Config
from journey.pets_trajectory import build_merged_trajectory
from recorder.replay import replay_pets_trajectory

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

PAGE1_HTML = "<!DOCTYPE html><html><body><h1>Home</h1></body></html>"
PAGE2_HTML = "<!DOCTYPE html><html><body><h1>Privacy</h1></body></html>"


def _run(args):
    return subprocess.run(
        [sys.executable, os.path.join(REPO_ROOT, "compare_site.py"), *args],
        capture_output=True, text=True,
    )


@pytest.fixture
def site_dir():
    # A short-named temp dir (tempfile.mkdtemp()'s default prefix), NOT
    # pytest's own tmp_path -- pytest's own path segments
    # ("pytest-of-<user>", the per-test node id) are 20+ characters of
    # [A-Za-z0-9_-], which recorder/redaction.py::redact_url()'s own
    # _OPAQUE_PATH_SEGMENT heuristic (session-id-shaped path segment ->
    # "[TOKEN]") would redact -- a real property of redact_url, not a
    # test bug, but it would make "ours" (redacted) and "theirs" (never
    # redacted -- journey/pets_trajectory.py reads urls.txt verbatim)
    # diverge on a file:// URL for a reason that has nothing to do with
    # compare_site.py's own comparison logic. dir="/tmp" specifically
    # (not the default $TMPDIR) -- on macOS $TMPDIR itself
    # (/private/var/folders/<xx>/<opaque-hash>/T/) already contains an
    # opaque-looking segment outside this fixture's control; /tmp is a
    # short, stable path with no such segment.
    path = tempfile.mkdtemp(dir="/tmp", prefix="cs")
    with open(os.path.join(path, "page1.html"), "w", encoding="utf-8") as f:
        f.write(PAGE1_HTML)
    with open(os.path.join(path, "page2.html"), "w", encoding="utf-8") as f:
        f.write(PAGE2_HTML)
    yield path
    shutil.rmtree(path, ignore_errors=True)


def _build_fixture_agent_output(tmp_path, domain, site_dir):
    agent_output = tmp_path / "agent_output"
    run_dir = agent_output / domain / "sneaking_few_shot_role_prompting_with_CoT" / "gpt-5" / "20261101-000000"
    run_dir.mkdir(parents=True)
    urls = [
        pathlib.Path(os.path.join(site_dir, "page1.html")).as_uri(),
        pathlib.Path(os.path.join(site_dir, "page2.html")).as_uri(),
    ]
    (run_dir / "urls.txt").write_text("\n".join(urls), encoding="utf-8")
    (run_dir / "model_actions.json").write_text("[]", encoding="utf-8")
    return str(agent_output), urls


def _record_replay_episode(tmp_path, domain, agent_output, model):
    trajectory = build_merged_trajectory(agent_output, domain, model)
    storage_dir = str(tmp_path / "storage")
    replay_pets_trajectory(
        storage_dir=storage_dir,
        episode_id="episode_compare_test",
        site_domain=domain,
        sector="other",
        goal_id="ccpa_right_to_access",
        goal_description="Compare-site test.",
        operator="test-operator",
        config=Config(),
        merged_trajectory=trajectory,
        pets_run_root=agent_output,
        pets_model=model,
        headless=True,
        settle_seconds=0.0,
    )
    return storage_dir, trajectory


def test_url_diff_shows_full_match_when_ours_equals_theirs(tmp_path, site_dir):
    domain = "compare-test.local"
    agent_output, _urls = _build_fixture_agent_output(tmp_path, domain, site_dir)
    storage_dir, _trajectory = _record_replay_episode(tmp_path, domain, agent_output, "gpt-5")

    result = _run([domain, "--pets-run-root", agent_output, "--model", "gpt-5", "--label", "gpt5", "--storage", storage_dir])
    assert result.returncode == 0, result.stderr
    assert "Match: 2/2." in result.stdout
    assert "No pages seen by one tool and not the other." in result.stdout


def test_no_replay_episode_fails_cleanly(tmp_path, site_dir):
    domain = "never-replayed.local"
    agent_output, _urls = _build_fixture_agent_output(tmp_path, domain, site_dir)

    result = _run(
        [domain, "--pets-run-root", agent_output, "--model", "gpt-5", "--label", "gpt5", "--storage", str(tmp_path / "storage")]
    )
    assert result.returncode == 1
    assert "no replay episode found" in result.stderr


def test_ground_truth_adds_per_pattern_table(tmp_path, site_dir):
    domain = "compare-gt-test.local"
    agent_output, _urls = _build_fixture_agent_output(tmp_path, domain, site_dir)
    storage_dir, _trajectory = _record_replay_episode(tmp_path, domain, agent_output, "gpt-5")

    # "theirs" final_result.json, same real observed shape pets_scorer's
    # own tests already use.
    their_run_dir = os.path.join(
        agent_output, domain, "sneaking_few_shot_role_prompting_with_CoT", "gpt-5", "20261101-000000"
    )
    with open(os.path.join(their_run_dir, "final_result.json"), "w", encoding="utf-8") as f:
        json.dump({
            "observed_submission_methods": [], "meets_two_method_requirement": None, "form_fields": [],
            "dark_patterns_detected": [
                {"pattern_name": "Conflicting Information", "status": "found", "evidence": [],
                 "short_rationale": "x", "matching_confidence": 0.9},
            ],
            "verification_issue": None,
        }, f)

    gt_path = tmp_path / "gt.csv"
    with open(gt_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f, fieldnames=["site", "family", "pattern", "label", "confidence", "evidence_notes", "annotator", "date"]
        )
        writer.writeheader()
        writer.writerow({
            "site": domain, "family": "sneaking", "pattern": "Conflicting Information", "label": "found",
            "confidence": "0.9", "evidence_notes": "", "annotator": "tester", "date": "2026-11-21",
        })

    result = _run([
        domain, "--pets-run-root", agent_output, "--model", "gpt-5", "--label", "gpt5",
        "--storage", storage_dir, "--ground-truth", str(gt_path),
    ])
    assert result.returncode == 0, result.stderr
    assert "Conflicting Information" in result.stdout
    assert "found" in result.stdout
    assert "(no output)" in result.stdout  # "ours" never ingested a pets_comparison response in this test
    assert "ours (gpt5)" in result.stdout
    assert "theirs (gpt-5)" in result.stdout


def test_help_delegates_without_crashing():
    result = _run(["--help"])
    assert result.returncode == 0
    assert "pets-run-root" in result.stdout
