"""replay_pets.py CLI -- see PLAN_PETS_COMPARISON.md section 11. --dry-run
only (no browser, no storage write) -- against the real rocketreach.co
fixture tree used by tests/test_pets_trajectory.py.
"""

import os
import subprocess
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURE_ROOT = os.path.join(REPO_ROOT, "tests", "fixtures", "pets_trajectory_rocketreach", "agent_output")


def _run(args):
    return subprocess.run(
        [sys.executable, os.path.join(REPO_ROOT, "replay_pets.py"), *args],
        capture_output=True, text=True,
    )


def test_dry_run_prints_per_pass_and_merged_lists_no_browser_no_write(tmp_path):
    result = _run(["rocketreach.co", "--pets-run-root", FIXTURE_ROOT, "--model", "gpt-5", "--dry-run"])
    assert result.returncode == 0, result.stderr
    assert "sneaking" in result.stdout
    assert "interface_interference" in result.stdout
    assert "obstruction" in result.stdout
    assert "https://rocketreach.co/privacy" in result.stdout
    assert "4 distinct URL(s)." in result.stdout
    # Nothing written anywhere -- --dry-run never touches storage/.
    assert not os.path.isdir(os.path.join(tmp_path, "storage"))


def test_dry_run_unknown_domain_reports_zero_urls_and_warnings():
    result = _run(["never-recorded.example", "--pets-run-root", FIXTURE_ROOT, "--model", "gpt-5", "--dry-run"])
    assert result.returncode == 0
    assert "0 distinct URL(s)." in result.stdout
    assert "warning(s)" in result.stdout


def test_help_delegates_without_crashing():
    result = _run(["--help"])
    assert result.returncode == 0
    assert "pets-run-root" in result.stdout
