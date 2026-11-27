import json
import os

from llm.cost_aggregate import aggregate_by_episode


def _write_usage(payload_root, episode_id, role, usage):
    d = os.path.join(payload_root, episode_id, role)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "usage.json"), "w", encoding="utf-8") as f:
        json.dump(usage, f)


def test_cache_hit_rate_computed_from_cached_over_input_tokens(tmp_path):
    payload_root = str(tmp_path)
    _write_usage(payload_root, "ep1", "attribute/asymmetry", {
        "input_tokens": 1000, "output_tokens": 50, "cached_tokens": 400, "estimated_cost_usd": 0.01,
    })
    totals = aggregate_by_episode(payload_root)
    assert totals["ep1"]["cached_tokens"] == 400
    assert totals["ep1"]["cache_hit_rate"] == 0.4


def test_cache_hit_rate_none_when_no_input_tokens(tmp_path):
    payload_root = str(tmp_path)
    _write_usage(payload_root, "ep1", "attribute/asymmetry", {
        "input_tokens": 0, "output_tokens": 0, "estimated_cost_usd": None,
    })
    totals = aggregate_by_episode(payload_root)
    assert totals["ep1"]["cache_hit_rate"] is None


def test_cache_hit_rate_zero_when_usage_json_predates_this_field(tmp_path):
    # An older usage.json, written before cached_tokens existed, has no
    # such key at all -- must not KeyError, and reads as zero cache hits.
    payload_root = str(tmp_path)
    _write_usage(payload_root, "ep1", "attribute/asymmetry", {
        "input_tokens": 1000, "output_tokens": 50, "estimated_cost_usd": 0.01,
    })
    totals = aggregate_by_episode(payload_root)
    assert totals["ep1"]["cached_tokens"] == 0
    assert totals["ep1"]["cache_hit_rate"] == 0.0


def test_cached_tokens_sum_across_multiple_calls(tmp_path):
    payload_root = str(tmp_path)
    _write_usage(payload_root, "ep1", "attribute/asymmetry", {
        "input_tokens": 1000, "output_tokens": 50, "cached_tokens": 400, "estimated_cost_usd": 0.01,
    })
    _write_usage(payload_root, "ep1", "attribute/covertness", {
        "input_tokens": 2000, "output_tokens": 100, "cached_tokens": 1000, "estimated_cost_usd": 0.02,
    })
    totals = aggregate_by_episode(payload_root)
    assert totals["ep1"]["cached_tokens"] == 1400
    assert totals["ep1"]["input_tokens"] == 3000
    assert totals["ep1"]["cache_hit_rate"] == round(1400 / 3000, 4)
