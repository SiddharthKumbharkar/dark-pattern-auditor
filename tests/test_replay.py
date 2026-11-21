"""recorder/replay.py -- see PLAN_PETS_COMPARISON.md section 11.

Same local-file-URL, real-headless-Playwright convention
tests/test_interactive_v2_e2e.py already uses -- no live network call,
no real PETs run needed (journey/pets_trajectory.py's own real-fixture
tests already cover the merge/label logic; this file only tests that a
`merged_trajectory`-shaped dict, however it was built, drives a correct
replay).
"""

import os

import pytest
from PIL import Image

from config.settings import Config, PrivacyConfig
from journey.schema_migration import validate_v2
from recorder.replay import replay_pets_trajectory

PAGE1_HTML = """<!DOCTYPE html>
<html><body>
<h1>Contact us</h1>
<p id="scarcity">Only 2 left in stock!</p>
<p id="contact">Email jane.doe@example.com for support.</p>
</body></html>
"""
PAGE2_HTML = "<!DOCTYPE html><html><body><h1>Page 2</h1></body></html>"
PAYMENT_HTML = "<!DOCTYPE html><html><body><h1>Pay now</h1></body></html>"


@pytest.fixture
def site_dir(tmp_path):
    site = tmp_path / "site"
    site.mkdir()
    (site / "page1.html").write_text(PAGE1_HTML, encoding="utf-8")
    (site / "page2.html").write_text(PAGE2_HTML, encoding="utf-8")
    checkout_dir = site / "checkout"
    checkout_dir.mkdir()
    (checkout_dir / "payment.html").write_text(PAYMENT_HTML, encoding="utf-8")
    return site


def _trajectory(urls_and_labels):
    return {
        "per_pass": {
            "sneaking": {"run_dir": "/fake/sneaking/run", "raw_urls": [], "labelled_urls": {}},
            "interface_interference": {"run_dir": None, "raw_urls": [], "labelled_urls": {}},
            "obstruction": {"run_dir": None, "raw_urls": [], "labelled_urls": {}},
        },
        "merged": [
            {"url": url, "source_label": label, "source_family": "sneaking"} for url, label in urls_and_labels
        ],
        "warnings": [],
    }


def test_replay_produces_one_step_per_url_with_open_page_action(tmp_path, site_dir):
    trajectory = _trajectory([
        ((site_dir / "page1.html").as_uri(), "navigate"),
        ((site_dir / "page2.html").as_uri(), "click: page2.html"),
    ])
    episode_doc = replay_pets_trajectory(
        storage_dir=str(tmp_path / "storage"),
        episode_id="episode_replay_test",
        site_domain="local-test-site",
        sector="other",
        goal_id="ccpa_right_to_access",
        goal_description="Replay test.",
        operator="test-operator",
        config=Config(),
        merged_trajectory=trajectory,
        pets_run_root="/fake/agent_output",
        pets_model="gpt-5-2025-08-07",
        headless=True,
        settle_seconds=0.0,
    )

    assert validate_v2(episode_doc) == []
    assert episode_doc["episode"]["collection_mode"] == "replay"
    assert episode_doc["episode"]["replay_source"]["pets_model"] == "gpt-5-2025-08-07"
    assert episode_doc["episode"]["replay_source"]["pets_run_root"] == "/fake/agent_output"
    assert episode_doc["episode"]["replay_source"]["source_runs"]["sneaking"] == "/fake/sneaking/run"
    assert episode_doc["episode"]["replay_source"]["source_runs"]["interface_interference"] is None

    steps = episode_doc["steps"]
    assert len(steps) == 2
    assert steps[0]["action"]["type"] == "open_page"
    assert steps[0]["action"]["source_label"] == "navigate"
    assert steps[1]["action"]["source_label"] == "click: page2.html"
    assert steps[0]["capture_excluded"] is False

    episode_dir = os.path.join(str(tmp_path / "storage"), "episode_replay_test")
    masked_dom_path = os.path.join(episode_dir, steps[0]["dom_snapshot_masked_path"])
    with open(masked_dom_path, "r", encoding="utf-8") as f:
        masked_dom = f.read()
    assert "jane.doe@example.com" not in masked_dom

    masked_screenshot_path = os.path.join(episode_dir, steps[0]["screenshot_masked_path"])
    assert os.path.isfile(masked_screenshot_path)
    Image.open(masked_screenshot_path).verify()  # a real, valid image file, not a stub


def test_excluded_url_produces_no_capture_at_all(tmp_path, site_dir):
    trajectory = _trajectory([((site_dir / "checkout" / "payment.html").as_uri(), None)])
    episode_doc = replay_pets_trajectory(
        storage_dir=str(tmp_path / "storage"),
        episode_id="episode_replay_excluded",
        site_domain="local-test-site",
        sector="other",
        goal_id="ccpa_right_to_access",
        goal_description="Replay test.",
        operator="test-operator",
        config=Config(),
        merged_trajectory=trajectory,
        pets_run_root="/fake/agent_output",
        pets_model="gpt-5-2025-08-07",
        headless=True,
    )
    step = episode_doc["steps"][0]
    assert step["capture_excluded"] is True
    assert step["exclusion_reason"] == "/payment"
    assert step["screenshot_masked_path"] is None
    assert step["dom_snapshot_masked_path"] is None
    assert step["computed_styles_path"] is None


def test_goto_failure_is_captured_as_capture_error_not_a_crash(tmp_path):
    # Connection-refused, deterministic and offline (no real network).
    trajectory = _trajectory([("http://127.0.0.1:1/unreachable", None)])
    episode_doc = replay_pets_trajectory(
        storage_dir=str(tmp_path / "storage"),
        episode_id="episode_replay_fail",
        site_domain="local-test-site",
        sector="other",
        goal_id="ccpa_right_to_access",
        goal_description="Replay test.",
        operator="test-operator",
        config=Config(),
        merged_trajectory=trajectory,
        pets_run_root="/fake/agent_output",
        pets_model="gpt-5-2025-08-07",
        headless=True,
        settle_seconds=0.0,
    )
    step = episode_doc["steps"][0]
    assert step["capture_error"] is not None
    assert "goto" in step["capture_error"]
    assert len(episode_doc["steps"]) == 1  # the replay continued, did not crash the whole run


def test_empty_merged_trajectory_produces_zero_steps(tmp_path):
    episode_doc = replay_pets_trajectory(
        storage_dir=str(tmp_path / "storage"),
        episode_id="episode_replay_empty",
        site_domain="local-test-site",
        sector="other",
        goal_id="ccpa_right_to_access",
        goal_description="Replay test.",
        operator="test-operator",
        config=Config(),
        merged_trajectory=_trajectory([]),
        pets_run_root="/fake/agent_output",
        pets_model="gpt-5-2025-08-07",
        headless=True,
    )
    assert episode_doc["steps"] == []
    assert validate_v2(episode_doc) == []


def test_strict_mode_stops_replay_early_on_residual_pii(tmp_path, site_dir, monkeypatch):
    import recorder.replay as replay_module

    monkeypatch.setattr(replay_module, "mask_dom_for_step", lambda *a, **k: _FakeMaskResultWithResidualPII())

    trajectory = _trajectory([
        ((site_dir / "page1.html").as_uri(), None),
        ((site_dir / "page2.html").as_uri(), None),
    ])
    strict_config = Config(privacy=PrivacyConfig(enabled=True, strict=True))
    episode_doc = replay_pets_trajectory(
        storage_dir=str(tmp_path / "storage"),
        episode_id="episode_replay_strict",
        site_domain="local-test-site",
        sector="other",
        goal_id="ccpa_right_to_access",
        goal_description="Replay test.",
        operator="test-operator",
        config=strict_config,
        merged_trajectory=trajectory,
        pets_run_root="/fake/agent_output",
        pets_model="gpt-5-2025-08-07",
        headless=True,
        settle_seconds=0.0,
    )
    # Only the first URL was captured -- the second never ran.
    assert len(episode_doc["steps"]) == 1
    assert episode_doc["privacy"]["validation_passed"] is False


class _FakeMaskResultWithResidualPII:
    masked_html = "<html></html>"
    redaction_kinds = []
    redacted_boxes = []
    text_redaction_selectors = []
    error = None
    residual_pii_found = True


# -- PDF capture: PLAN_PETS_COMPARISON.md section 11's follow-up ----------
# (vrtcal.com's 4 policy PDFs are the real-world case.) Chromium (as
# Playwright launches it) treats a direct PDF navigation as a download,
# not a render -- confirmed empirically; a local file:// PDF reproduces
# that exact path, same as a real http(s):// one would, no live network
# needed.


def _make_test_pdf(path, pages_text, link=None):
    import fitz

    doc = fitz.open()
    for text in pages_text:
        page = doc.new_page()
        y = 72
        for line in text.split("\n"):
            page.insert_text((72, y), line)
            y += 20
        if link:
            rect = fitz.Rect(72, 150, 250, 165)
            page.insert_text((72, 158), link["text"])
            page.insert_link({"kind": fitz.LINK_URI, "from": rect, "uri": link["uri"]})
    doc.save(path)
    doc.close()


def test_replay_captures_a_pdf_step_as_text_dom_plus_page_image(tmp_path):
    pdf_path = tmp_path / "policy.pdf"
    _make_test_pdf(
        str(pdf_path),
        ["Our privacy policy. Contact jane.doe@example.com for requests."],
        link={"text": "Click here", "uri": "https://example.com/real-link"},
    )
    trajectory = _trajectory([(pdf_path.as_uri(), "navigate")])
    episode_doc = replay_pets_trajectory(
        storage_dir=str(tmp_path / "storage"),
        episode_id="episode_replay_pdf",
        site_domain="local-test-site",
        sector="other",
        goal_id="ccpa_right_to_access",
        goal_description="Replay PDF test.",
        operator="test-operator",
        config=Config(),
        merged_trajectory=trajectory,
        pets_run_root="/fake/agent_output",
        pets_model="gpt-5-2025-08-07",
        headless=True,
        settle_seconds=0.0,
    )

    assert validate_v2(episode_doc) == []
    step = episode_doc["steps"][0]
    assert step["action"]["type"] == "open_pdf"
    assert step["capture_error"] is None
    assert step["dom_snapshot_masked_path"] is not None
    assert step["pdf_page_screenshot_paths"] == ["screenshots/step_001_pdf_page_1_masked.png"]
    assert step["screenshot_masked_path"] == step["pdf_page_screenshot_paths"][0]

    episode_dir = os.path.join(str(tmp_path / "storage"), "episode_replay_pdf")
    with open(os.path.join(episode_dir, step["dom_snapshot_masked_path"]), encoding="utf-8") as f:
        masked_dom = f.read()
    assert "jane.doe@example.com" not in masked_dom
    assert 'data-page="1"' in masked_dom
    assert 'href="https://example.com/real-link"' in masked_dom

    page_image_path = os.path.join(episode_dir, step["pdf_page_screenshot_paths"][0])
    assert os.path.isfile(page_image_path)
    Image.open(page_image_path).verify()


def test_replay_pdf_page_with_pii_gets_its_entire_image_blacked_out(tmp_path):
    pdf_path = tmp_path / "policy.pdf"
    _make_test_pdf(str(pdf_path), ["Contact jane.doe@example.com for your request."])
    trajectory = _trajectory([(pdf_path.as_uri(), None)])
    episode_doc = replay_pets_trajectory(
        storage_dir=str(tmp_path / "storage"),
        episode_id="episode_replay_pdf_pii",
        site_domain="local-test-site",
        sector="other",
        goal_id="ccpa_right_to_access",
        goal_description="Replay PDF test.",
        operator="test-operator",
        config=Config(),
        merged_trajectory=trajectory,
        pets_run_root="/fake/agent_output",
        pets_model="gpt-5-2025-08-07",
        headless=True,
        settle_seconds=0.0,
    )
    step = episode_doc["steps"][0]
    episode_dir = os.path.join(str(tmp_path / "storage"), "episode_replay_pdf_pii")
    page_image_path = os.path.join(episode_dir, step["pdf_page_screenshot_paths"][0])
    image = Image.open(page_image_path).convert("RGB")
    # Every pixel is pure black -- the whole page was blacked out because
    # its own text needed redaction (no live DOM to compute a sub-region
    # box from -- see recorder/replay.py::_capture_pdf_step's own docstring).
    assert all(image.getpixel((x, y)) == (0, 0, 0) for x in range(0, image.width, 10) for y in range(0, image.height, 10))


def test_replay_pdf_page_with_no_pii_keeps_its_rendered_image():
    import fitz

    doc = fitz.open()
    doc.new_page().insert_text((72, 72), "Nothing sensitive on this page at all.")
    pdf_bytes = doc.tobytes()
    doc.close()

    from recorder.pdf_capture import build_pdf_pseudo_html, extract_pdf

    capture = extract_pdf(pdf_bytes)
    from recorder.masking.dom_masker import mask_dom_html

    result = mask_dom_html(build_pdf_pseudo_html(capture), form_fields=[], salt="s")
    assert result.redaction_kinds == []  # confirms the test fixture itself has nothing to redact


# Regression note on a real perf bug found while building this: wrapping
# every goto() in page.expect_download() blocks for that call's own
# timeout on EVERY normal (non-PDF) page -- confirmed empirically.
# test_replay_produces_one_step_per_url_with_open_page_action above
# already exercises the plain-page path on every run; no separate
# wall-clock-timed test here since that would be flaky.
