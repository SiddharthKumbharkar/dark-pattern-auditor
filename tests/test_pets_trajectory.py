"""journey/pets_trajectory.py -- see PLAN_PETS_COMPARISON.md section 11.
The real-shaped fixtures under tests/fixtures/pets_trajectory_rocketreach/
are VERBATIM copies of a real rocketreach.co gpt-5 run's urls.txt/
model_actions.json (manually content-checked before committing: only
privacy@rocketreach.co -- the site's own published contact address -- and
test.ca.consumer@example.com -- an obviously-synthetic test persona the
PETs agent itself typed -- appear in them; no real third-party PII).
"""

import os

from journey.pets_trajectory import (
    build_merged_trajectory,
    label_urls_for_pass,
    normalize_url,
    pets_agent_saw_substantive_content,
    read_extracted_content,
    read_model_actions,
    read_urls_txt,
)

FIXTURE_ROOT = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "fixtures", "pets_trajectory_rocketreach", "agent_output"
)


# -- normalize_url ------------------------------------------------------


def test_preserves_fragment():
    # Changed, deliberately, from this function's own prior behavior --
    # see normalize_url()'s docstring: a hash-routed SPA's real content
    # lives behind its fragment (zs.com's own BigID consumer-request
    # portal is the real case that caught this). normalize_url() is what
    # recorder/replay.py navigates to directly, so it must keep the
    # fragment; see test_dedupe_key_still_strips_fragment below for the
    # narrower, private function that still strips it for de-duplication.
    assert normalize_url("https://example.com/privacy#section-2") == "https://example.com/privacy#section-2"


def test_dedupe_key_still_strips_fragment():
    from journey.pets_trajectory import _dedupe_key

    assert _dedupe_key("https://example.com/privacy#section-2") == "https://example.com/privacy"
    assert _dedupe_key("about:blank") is None


def test_about_blank_is_dropped():
    assert normalize_url("about:blank") is None


def test_chrome_scheme_is_dropped_case_insensitively():
    assert normalize_url("Chrome://settings") is None


def test_www_and_bare_domain_are_not_collapsed():
    # Deliberate -- see module docstring: collapsing these would assert a
    # redirect relationship the raw urls.txt data doesn't actually make.
    assert normalize_url("https://www.example.com") != normalize_url("https://example.com")


def test_empty_and_whitespace_only_are_dropped():
    assert normalize_url("") is None
    assert normalize_url("   ") is None


# -- read_urls_txt / read_model_actions (real fixture files) -------------


def test_read_urls_txt_reads_real_fixture():
    run_dir = os.path.join(
        FIXTURE_ROOT, "rocketreach.co", "sneaking_few_shot_role_prompting_with_CoT", "gpt-5", "20261118-162517"
    )
    urls = read_urls_txt(run_dir)
    assert len(urls) == 12
    assert urls[0] == "https://www.rocketreach.co"


def test_read_urls_txt_missing_file_returns_empty():
    assert read_urls_txt("/does/not/exist") == []


def test_read_model_actions_reads_real_fixture_as_valid_json():
    run_dir = os.path.join(
        FIXTURE_ROOT, "rocketreach.co", "sneaking_few_shot_role_prompting_with_CoT", "gpt-5", "20261118-162517"
    )
    actions = read_model_actions(run_dir)
    assert isinstance(actions, list)
    assert len(actions) > 0
    assert actions[0]["navigate"]["url"] == "https://www.rocketreach.co"


# -- label_urls_for_pass: best-effort action correlation ------------------


def test_first_navigate_resolves_to_a_label():
    run_dir = os.path.join(
        FIXTURE_ROOT, "rocketreach.co", "sneaking_few_shot_role_prompting_with_CoT", "gpt-5", "20261118-162517"
    )
    urls = read_urls_txt(run_dir)
    actions = read_model_actions(run_dir)
    labels = label_urls_for_pass(urls, actions)
    assert labels["https://www.rocketreach.co"] == "navigate"


def test_switch_only_revisit_comes_back_none_not_a_wrong_guess():
    # rocketreach.co's own sneaking pass: "https://rocketreach.co/" is
    # reached by a tab switch, not a fresh navigate/click -- no action
    # in model_actions.json targets it directly. Must be None, not a
    # fabricated label.
    run_dir = os.path.join(
        FIXTURE_ROOT, "rocketreach.co", "sneaking_few_shot_role_prompting_with_CoT", "gpt-5", "20261118-162517"
    )
    urls = read_urls_txt(run_dir)
    actions = read_model_actions(run_dir)
    labels = label_urls_for_pass(urls, actions)
    assert labels["https://rocketreach.co/"] is None


def test_click_href_is_extracted_and_labelled():
    run_dir = os.path.join(
        FIXTURE_ROOT, "rocketreach.co", "sneaking_few_shot_role_prompting_with_CoT", "gpt-5", "20261118-162517"
    )
    urls = read_urls_txt(run_dir)
    actions = read_model_actions(run_dir)
    labels = label_urls_for_pass(urls, actions)
    assert labels["https://rocketreach.co/privacy"].startswith("click:")


def test_an_action_is_never_matched_to_two_different_urls():
    labels = label_urls_for_pass(
        ["https://example.com/a", "https://example.com/a", "https://example.com/b"],
        [
            {"navigate": {"url": "https://example.com/a"}, "interacted_element": None},
            {"navigate": {"url": "https://example.com/b"}, "interacted_element": None},
        ],
    )
    assert labels["https://example.com/a"] == "navigate"
    assert labels["https://example.com/b"] == "navigate"


def test_no_matching_action_at_all_is_none():
    labels = label_urls_for_pass(["https://example.com/mystery"], [])
    assert labels["https://example.com/mystery"] is None


def test_relative_href_resolved_against_the_previous_url():
    labels = label_urls_for_pass(
        ["https://example.com/", "https://example.com/privacy"],
        [
            {"navigate": {"url": "https://example.com/"}, "interacted_element": None},
            {
                "click": {"index": 1},
                "interacted_element": "DOMInteractedElement(node_name='A', attributes={'href': '/privacy'})",
            },
        ],
    )
    assert labels["https://example.com/privacy"] == "click: https://example.com/privacy"


# -- build_merged_trajectory: real 3-pass merge ---------------------------


def test_build_merged_trajectory_against_real_rocketreach_fixture():
    result = build_merged_trajectory(FIXTURE_ROOT, "rocketreach.co", "gpt-5")
    assert result["warnings"] == []
    assert set(result["per_pass"]) == {"sneaking", "interface_interference", "obstruction"}

    merged_urls = [entry["url"] for entry in result["merged"]]
    # All three passes converge on the same 4 distinct pages -- confirmed
    # by hand against the real urls.txt content for all three passes.
    assert merged_urls == [
        "https://www.rocketreach.co",
        "https://rocketreach.co/",
        "https://rocketreach.co/privacy",
        "https://rocketreach.co/remove-profile",
    ]


def test_merged_entries_are_sourced_from_the_earliest_pass_by_timestamp():
    # Regression test for a real bug: sorting passes by their full run_dir
    # PATH sorts by the family-name prefix alphabetically
    # ("interface_interference_..." < "sneaking_..."), not chronologically.
    # Every merged entry here must come from "sneaking" (run timestamp
    # 20261118-162517, earliest of the 3).
    result = build_merged_trajectory(FIXTURE_ROOT, "rocketreach.co", "gpt-5")
    assert all(entry["source_family"] == "sneaking" for entry in result["merged"])


def test_build_merged_trajectory_warns_on_missing_family_run():
    result = build_merged_trajectory(FIXTURE_ROOT, "rocketreach.co", "gpt-5.6-luna")
    assert len(result["warnings"]) == 3  # no run recorded for any family under this model
    assert result["merged"] == []


def test_build_merged_trajectory_unknown_domain_warns_for_every_family():
    result = build_merged_trajectory(FIXTURE_ROOT, "never-recorded.example", "gpt-5")
    assert len(result["warnings"]) == 3
    assert result["merged"] == []


def test_per_pass_raw_urls_preserve_duplicates_for_transparency():
    result = build_merged_trajectory(FIXTURE_ROOT, "rocketreach.co", "gpt-5")
    sneaking_raw = result["per_pass"]["sneaking"]["raw_urls"]
    assert len(sneaking_raw) == 12  # unfiltered, exactly what's on disk
    assert sneaking_raw.count("https://rocketreach.co/privacy") > 1


def test_merged_dedupes_on_fragment_stripped_key_but_keeps_the_real_fragment(tmp_path):
    # Real bug, found on zs.com's own BigID consumer-request portal
    # (https://zs.bigidprivacy.cloud/consumer/#/yP0Jyi4zet/10002, visited
    # repeatedly across all 3 passes, always with this same fragment) --
    # the merged trajectory must collapse repeated visits to ONE entry
    # (same as before) but that entry's own "url" must keep the real,
    # first-seen fragment, not strip it to the bare app root.
    domain = "fragment-site.example"
    model = "gpt-5"
    for family, stamp, urls in [
        ("sneaking", "20261121-100000", [
            "https://fragment-site.example/",
            "https://fragment-site.example/consumer/#/route-a/1",
            "https://fragment-site.example/consumer/#/route-a/1",
        ]),
        ("interface_interference", "20261121-110000", [
            "https://fragment-site.example/consumer/#/route-a/1",
        ]),
        ("obstruction", "20261121-120000", [
            "https://fragment-site.example/consumer/#/route-b/2",
        ]),
    ]:
        run_dir = tmp_path / domain / f"{family}_few_shot_role_prompting_with_CoT" / model / stamp
        run_dir.mkdir(parents=True)
        (run_dir / "urls.txt").write_text("\n".join(urls) + "\n", encoding="utf-8")
        (run_dir / "model_actions.json").write_text("[]", encoding="utf-8")

    result = build_merged_trajectory(str(tmp_path), domain, model)
    merged_urls = [entry["url"] for entry in result["merged"]]
    assert merged_urls == [
        "https://fragment-site.example/",
        # First-seen fragment kept, repeated visits (same dedupe key)
        # collapsed to this one entry -- the later obstruction pass's
        # different fragment (#/route-b/2) never appears at all, exactly
        # like a real duplicate-page visit would be dropped pre-fix.
        "https://fragment-site.example/consumer/#/route-a/1",
    ]


# -- read_extracted_content / pets_agent_saw_substantive_content ----------


def test_read_extracted_content_reads_the_file(tmp_path):
    (tmp_path / "extracted_content.txt").write_text("hello world", encoding="utf-8")
    assert read_extracted_content(str(tmp_path)) == "hello world"


def test_read_extracted_content_missing_file_returns_empty_string(tmp_path):
    assert read_extracted_content(str(tmp_path)) == ""


def test_read_extracted_content_none_run_dir_returns_empty_string():
    assert read_extracted_content(None) == ""


def test_pets_agent_saw_substantive_content_true_for_real_zs_com_shape():
    # Real shape, lightly trimmed, from zs.com's own
    # interface_interference pass extracted_content.txt -- confirms the
    # real BigID URL (with its real fragment) is found and judged
    # substantive.
    content = (
        "- Portal/Tool link text and URL: \"ZS Privacy Request Tool\" — "
        "https://zs.bigidprivacy.cloud/consumer/#/yP0Jyi4zet/10002\n"
        "- Quote: \"To exercise the rights described above, please submit "
        "a verifiable consumer request to us by e-mailing us at "
        "dataprivacy@zs.com.\"\n"
        "Welcome to the ZS Privacy Center ... Submit"
    )
    url = "https://zs.bigidprivacy.cloud/consumer/#/yP0Jyi4zet/10002"
    assert pets_agent_saw_substantive_content(content, url) is True


def test_pets_agent_saw_substantive_content_false_when_url_never_mentioned():
    assert pets_agent_saw_substantive_content("some unrelated commentary here", "https://example.com/x") is False


def test_pets_agent_saw_substantive_content_false_for_bare_url_with_no_surrounding_text():
    content = "https://example.com/x"
    assert pets_agent_saw_substantive_content(content, "https://example.com/x") is False


def test_pets_agent_saw_substantive_content_matches_fragment_stripped_form_too():
    # The agent's own commentary sometimes quotes a URL without the
    # fragment it was actually visited with -- still a real match.
    content = "Opened https://example.com/consumer/ and filled out the full access-request form with name, email, address, and submitted it successfully after review."
    url = "https://example.com/consumer/#/some-real-route/42"
    assert pets_agent_saw_substantive_content(content, url) is True
