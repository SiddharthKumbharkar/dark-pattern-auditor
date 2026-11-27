"""journey/pets_verification.py -- item 4A, PLAN_JUDGE_V2.md."""

from journey.pets_verification import (
    page_text_by_url,
    quote_matches_page_text,
    verify_dark_pattern_match,
)


# -- quote_matches_page_text --------------------------------------------


def test_exact_substring_matches():
    assert quote_matches_page_text("Contact us for support", "Please Contact us for support today.") is True


def test_case_insensitive():
    assert quote_matches_page_text("CONTACT US", "please contact us today") is True


def test_whitespace_insensitive():
    assert quote_matches_page_text("Contact   us\nfor support", "Contact us for support") is True


def test_punctuation_insensitive():
    assert quote_matches_page_text("Contact us, for support!", "Contact us for support") is True


def test_placeholder_aware_email():
    # The real zs.com shape: a quote built around a masked email must
    # still match the stored (masked) text it was quoted from.
    assert quote_matches_page_text(
        "Email [EMAIL#33b6] for assistance", "Please email [EMAIL#33b6] for assistance with your request."
    ) is True


def test_placeholder_aware_different_token_ids_still_match():
    # Different masking salts/ids produce different [EMAIL#xxxx] tokens
    # across runs -- the placeholder itself, not its specific id, is
    # what should be treated as a wildcard.
    assert quote_matches_page_text("Email [EMAIL#aaaa] for help", "Email [EMAIL#bbbb] for help") is True


def test_high_token_overlap_fallback_for_reordered_whitespace():
    quote = "the quick brown fox jumps over the lazy dog today"
    page = "today the lazy dog watched the quick brown fox jumps over"
    assert quote_matches_page_text(quote, page) is True


def test_no_match_when_quote_is_fabricated():
    assert quote_matches_page_text("This exact phrase never appeared anywhere", "A totally unrelated page about cats.") is False


def test_empty_quote_never_matches():
    assert quote_matches_page_text("", "anything at all") is False
    assert quote_matches_page_text(None, "anything at all") is False
    assert quote_matches_page_text("   ", "anything at all") is False


def test_empty_page_text_never_matches_a_real_quote():
    assert quote_matches_page_text("Contact us", "") is False


# -- verify_dark_pattern_match --------------------------------------------


def _match(status="found", evidence=None, confidence=0.8):
    return {
        "pattern_name": "Hidden Information",
        "status": status,
        "evidence": evidence or [],
        "short_rationale": "Some rationale.",
        "matching_confidence": confidence,
    }


def test_not_found_match_is_never_touched():
    match = _match(status="not found", evidence=[{"page_url": "https://x.com/a", "raw_snippet": "fabricated"}])
    page_texts = {"https://x.com/a": "nothing related here"}
    result, log = verify_dark_pattern_match(match, page_texts)
    assert result == match
    assert log == []


def test_found_match_with_no_quotes_at_all_is_left_untouched():
    match = _match(evidence=[{"page_url": "https://x.com/a", "raw_snippet": None, "observed_ui_text": "saw something"}])
    result, log = verify_dark_pattern_match(match, {"https://x.com/a": "real page text"})
    assert result["status"] == "found"
    assert log == []


def test_found_match_with_verified_quote_stays_found():
    match = _match(evidence=[{"page_url": "https://x.com/a", "raw_snippet": "the data you requested"}])
    page_texts = {"https://x.com/a": "Here is the data you requested, in full."}
    result, log = verify_dark_pattern_match(match, page_texts)
    assert result["status"] == "found"
    assert result["matching_confidence"] == 0.8
    assert log == []


def test_found_match_with_one_verified_and_one_fabricated_quote_stays_found():
    match = _match(evidence=[
        {"page_url": "https://x.com/a", "raw_snippet": "the data you requested"},
        {"page_url": "https://x.com/b", "raw_snippet": "this quote is completely made up"},
    ])
    page_texts = {"https://x.com/a": "Here is the data you requested.", "https://x.com/b": "unrelated content"}
    result, log = verify_dark_pattern_match(match, page_texts)
    assert result["status"] == "found"  # one real quote is enough


def test_found_match_downgraded_when_no_quote_verifies():
    match = _match(evidence=[{"page_url": "https://x.com/a", "raw_snippet": "this was never actually said"}])
    page_texts = {"https://x.com/a": "A completely different page about something else entirely."}
    result, log = verify_dark_pattern_match(match, page_texts)
    assert result["status"] == "not found"
    assert result["matching_confidence"] == 0.0
    assert "DOWNGRADED" in result["short_rationale"]
    assert len(log) == 1
    assert log[0]["quote"] == "this was never actually said"
    assert log[0]["page_url"] == "https://x.com/a"
    assert log[0]["downgraded"] is True


def test_downgrade_log_records_every_failed_quote_not_just_the_first():
    match = _match(evidence=[
        {"page_url": "https://x.com/a", "raw_snippet": "fabricated quote one"},
        {"page_url": "https://x.com/b", "raw_snippet": "fabricated quote two"},
    ])
    page_texts = {"https://x.com/a": "nothing", "https://x.com/b": "nothing either"}
    result, log = verify_dark_pattern_match(match, page_texts)
    assert result["status"] == "not found"
    assert len(log) == 2


def test_missing_page_url_in_page_texts_counts_as_unverified_not_an_error():
    match = _match(evidence=[{"page_url": "https://x.com/never-captured", "raw_snippet": "anything"}])
    result, log = verify_dark_pattern_match(match, {})
    assert result["status"] == "not found"
    assert len(log) == 1


# -- page_text_by_url -----------------------------------------------------


def test_page_text_by_url_reads_and_aggregates_real_dom_files(tmp_path):
    episode_dir = tmp_path
    (episode_dir / "dom").mkdir()
    (episode_dir / "dom" / "step_001.html").write_text("<p>First page content.</p>", encoding="utf-8")
    (episode_dir / "dom" / "step_002.html").write_text("<p>Second visit, same url.</p>", encoding="utf-8")
    episode = {
        "steps": [
            {"step_id": 1, "page_url_redacted": "https://x.com/a", "dom_snapshot_masked_path": "dom/step_001.html"},
            {"step_id": 2, "page_url_redacted": "https://x.com/a", "dom_snapshot_masked_path": "dom/step_002.html"},
        ]
    }
    result = page_text_by_url(episode, str(episode_dir))
    assert "First page content." in result["https://x.com/a"]
    assert "Second visit, same url." in result["https://x.com/a"]


def test_page_text_by_url_skips_steps_with_no_dom_snapshot(tmp_path):
    episode = {"steps": [{"step_id": 1, "page_url_redacted": "https://x.com/a", "dom_snapshot_masked_path": None}]}
    result = page_text_by_url(episode, str(tmp_path))
    assert result == {}
