"""judge.py -- Stage-2 LLM pass against a labelled episode COPY (see
PLAN_PETS_COMPARISON.md's Decision 2 and journey/episode_copy.py's own
docstring for why a copy exists at all). Only the --dry-run path and
fake-injected Stage-2 calls are exercised here -- real network calls need
real credentials and spend real money, same convention as
tests/test_auto_audit.py.
"""

import json
import os

import pytest

import auto_audit
import judge
from config.settings import Config
from journey.evidence_extractor import extract_evidence
from journey.attribute_runner import run_attributes
from journey.episode_copy import labelled_episode_id
from journey.schema_migration import load_episode
from recorder.interactive_v2 import EPISODE_FILENAME, InteractiveRecorderV2

SIGNUP_HTML = """<!DOCTYPE html>
<html><body>
<h1>Create your account</h1>
<button id="accept-btn" type="button"
  style="background:#000;color:#fff;font-size:20px;padding:14px;">Yes, sign me up</button>
<button id="reject-btn" type="button"
  style="background:#f5f5f5;color:#f0f0f0;font-size:8px;padding:2px;">No thanks</button>
</body></html>
"""


@pytest.fixture
def site_dir(tmp_path):
    site = tmp_path / "site"
    site.mkdir()
    (site / "signup.html").write_text(SIGNUP_HTML, encoding="utf-8")
    return site


@pytest.fixture
def ready_episode(tmp_path, site_dir):
    """A recorded episode with extract-evidence and run-attributes
    already run against it -- exactly the precondition judge.py's own
    readiness check requires (see its module docstring: judge.py does
    NOT run these stages itself)."""
    storage_dir = str(tmp_path / "storage")
    rec = InteractiveRecorderV2(
        storage_dir=storage_dir, episode_id="episode_judge_test",
        site_url=(site_dir / "signup.html").as_uri(), site_domain="judge-test.local",
        sector="ecommerce", goal_id="complete_signup", goal_description="judge test",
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


def _config_path(tmp_path, storage_dir, payload_root):
    path = tmp_path / "config.yaml"
    path.write_text(f"output:\n  root: {storage_dir}\npayload:\n  root: {payload_root}\n", encoding="utf-8")
    return str(path)


# -- readiness check: judge.py does not run extract-evidence/run-attributes -


def test_fails_cleanly_when_base_episode_has_no_evidence_yet(tmp_path, site_dir):
    storage_dir = str(tmp_path / "storage")
    rec = InteractiveRecorderV2(
        storage_dir=storage_dir, episode_id="episode_unready",
        site_url=(site_dir / "signup.html").as_uri(), site_domain="judge-test.local",
        sector="ecommerce", goal_id="complete_signup", goal_description="judge test",
        operator="test-operator", config=Config(),
    )
    rec.launch(headless=True)
    try:
        rec._poll_tick()
    finally:
        rec._teardown_browser()
        rec._cleanup_raw_artifacts()
    rec.finalize()

    payload_root = str(tmp_path / "payload")
    cfg_path = _config_path(tmp_path, storage_dir, payload_root)

    exit_code = judge.main(["episode_unready", "--model", "gpt-5-2025-08-07", "--label", "gpt5", "--dry-run", "--config", cfg_path])
    assert exit_code == 1
    assert not os.path.isdir(os.path.join(storage_dir, "episode_unready__gpt5"))  # never even copied


# -- preflight guard (missing credential) fires before the copy -------------


def test_missing_api_key_fails_before_copying_anything(monkeypatch, tmp_path, ready_episode):
    episode_path, storage_dir = ready_episode
    monkeypatch.setenv("LLM_BACKEND", "anthropic")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(judge, "load_dotenv", lambda *a, **k: None)
    payload_root = str(tmp_path / "payload")
    cfg_path = _config_path(tmp_path, storage_dir, payload_root)

    exit_code = judge.main(["episode_judge_test", "--model", "claude-sonnet-5", "--label", "gpt5", "--config", cfg_path])
    assert exit_code == 1
    assert not os.path.isdir(os.path.join(storage_dir, "episode_judge_test__gpt5"))


# -- dry run: copy + payloads, no API call, no spend --------------------------


def test_dry_run_copies_and_builds_payloads_for_every_attribute(monkeypatch, tmp_path, ready_episode):
    episode_path, storage_dir = ready_episode
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(judge, "load_dotenv", lambda *a, **k: None)
    payload_root = str(tmp_path / "payload")
    cfg_path = _config_path(tmp_path, storage_dir, payload_root)

    exit_code = judge.main([
        "episode_judge_test", "--model", "gpt-5-2025-08-07", "--label", "gpt5",
        "--backend", "openai", "--dry-run", "--config", cfg_path,
    ])
    assert exit_code == 0

    copied_id = labelled_episode_id("episode_judge_test", "gpt5")
    copied_dir = os.path.join(storage_dir, copied_id)
    assert os.path.isdir(copied_dir)

    copied_episode = load_episode(os.path.join(copied_dir, EPISODE_FILENAME))
    assert copied_episode["episode"]["episode_id"] == copied_id

    for attribute in ("asymmetry", "covertness", "deception", "information_hiding", "restriction", "disparate_treatment", "complexity"):
        assert os.path.isfile(os.path.join(payload_root, copied_id, "attribute", attribute, "prompt.txt"))
        assert not os.path.isfile(os.path.join(payload_root, copied_id, "attribute", attribute, "response.json"))
    assert os.path.isfile(os.path.join(payload_root, copied_id, "coordinator", "prompt.txt"))

    # the ORIGINAL (unlabelled) episode and its payload dir are untouched
    assert not os.path.isdir(os.path.join(payload_root, "episode_judge_test"))
    original = load_episode(os.path.join(episode_path, EPISODE_FILENAME))
    assert original["episode"]["episode_id"] == "episode_judge_test"
    assert not (original.get("mechanism_verdict") or {}).get("computed_output")


# -- fake Stage-2 calls: build-output runs against the COPY only ------------


def test_fake_stage2_pass_writes_computed_output_to_the_copy_only(monkeypatch, tmp_path, ready_episode):
    episode_path, storage_dir = ready_episode
    monkeypatch.setenv("LLM_BACKEND", "anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-never-used")
    monkeypatch.setattr(judge, "load_dotenv", lambda *a, **k: None)

    def _fake_call_for_judgement(pd, model, max_calls=None):
        leaf = os.path.basename(pd.rstrip("/"))
        if leaf == "coordinator":
            return {"pattern_combinations": []}
        return {"attribute": leaf, "verdict": "no", "severity": None, "confidence": 0.5, "evidence_pointers": [], "reasoning": "x"}

    monkeypatch.setattr(auto_audit, "call_for_judgement", _fake_call_for_judgement)

    payload_root = str(tmp_path / "payload")
    cfg_path = _config_path(tmp_path, storage_dir, payload_root)

    exit_code = judge.main([
        "episode_judge_test", "--model", "claude-sonnet-5", "--label", "gpt5", "--config", cfg_path,
    ])
    assert exit_code == 0

    copied_id = labelled_episode_id("episode_judge_test", "gpt5")
    copied_dir = os.path.join(storage_dir, copied_id)
    copied_episode = load_episode(os.path.join(copied_dir, EPISODE_FILENAME))
    assert (copied_episode.get("mechanism_verdict") or {}).get("computed_output")

    original = load_episode(os.path.join(episode_path, EPISODE_FILENAME))
    assert not (original.get("mechanism_verdict") or {}).get("computed_output")


def test_two_labels_against_the_same_base_episode_never_collide(monkeypatch, tmp_path, ready_episode):
    episode_path, storage_dir = ready_episode
    monkeypatch.setenv("LLM_BACKEND", "anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-never-used")
    monkeypatch.setattr(judge, "load_dotenv", lambda *a, **k: None)

    calls = {"gpt5": 0, "luna": 0}

    def _fake_call_for_judgement(pd, model, max_calls=None):
        calls["gpt5" if model == "gpt-5-2025-08-07" else "luna"] += 1
        leaf = os.path.basename(pd.rstrip("/"))
        if leaf == "coordinator":
            return {"pattern_combinations": []}
        return {"attribute": leaf, "verdict": "no", "severity": None, "confidence": 0.5, "evidence_pointers": [], "reasoning": model}

    monkeypatch.setattr(auto_audit, "call_for_judgement", _fake_call_for_judgement)

    payload_root = str(tmp_path / "payload")
    cfg_path = _config_path(tmp_path, storage_dir, payload_root)

    # the fixture's own episode is exactly 1 step -- _looks_empty() would
    # otherwise skip Stage 2 entirely (see test_fake_stage2_pass_... above,
    # which deliberately leaves that skip in place; this test is about the
    # two-label collision, not the skip guard, so it forces past it).
    assert judge.main(["episode_judge_test", "--model", "gpt-5-2025-08-07", "--label", "gpt5", "--force-stage2", "--config", cfg_path]) == 0
    assert judge.main(["episode_judge_test", "--model", "luna-snapshot", "--label", "luna", "--force-stage2", "--config", cfg_path]) == 0

    assert calls["gpt5"] == len(("asymmetry", "covertness", "deception", "information_hiding", "restriction", "disparate_treatment", "complexity")) + 1
    assert calls["luna"] == calls["gpt5"]

    gpt5_response = json.load(open(os.path.join(payload_root, "episode_judge_test__gpt5", "attribute", "asymmetry", "response.json"), encoding="utf-8"))
    luna_response = json.load(open(os.path.join(payload_root, "episode_judge_test__luna", "attribute", "asymmetry", "response.json"), encoding="utf-8"))
    assert gpt5_response["reasoning"] == "gpt-5-2025-08-07"
    assert luna_response["reasoning"] == "luna-snapshot"  # neither response.json overwrote the other


# -- --force-copy ------------------------------------------------------------


def test_force_copy_recreates_from_the_current_base_episode(monkeypatch, tmp_path, ready_episode):
    episode_path, storage_dir = ready_episode
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(judge, "load_dotenv", lambda *a, **k: None)
    payload_root = str(tmp_path / "payload")
    cfg_path = _config_path(tmp_path, storage_dir, payload_root)

    judge.main(["episode_judge_test", "--model", "gpt-5-2025-08-07", "--label", "gpt5", "--backend", "openai", "--dry-run", "--config", cfg_path])
    copied_dir = os.path.join(storage_dir, "episode_judge_test__gpt5")
    marker = os.path.join(copied_dir, "marker.txt")
    with open(marker, "w", encoding="utf-8") as f:
        f.write("stale")

    judge.main([
        "episode_judge_test", "--model", "gpt-5-2025-08-07", "--label", "gpt5",
        "--backend", "openai", "--dry-run", "--force-copy", "--config", cfg_path,
    ])
    assert not os.path.isfile(marker)
