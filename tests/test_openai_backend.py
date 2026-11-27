"""llm/backends/openai_backend.py -- the direct OpenAI API client. Same
hand-rolled-fake convention as tests/test_tcs_gpt4o_backend.py: a fake
`session` object shaped like `requests`' own `.post(...)` is injected via
the backend's `session=` constructor param, so no real network call is
ever made anywhere in this test file.
"""

import json
import os

import pytest
import requests

from llm.backends.base import LLMResult
from llm.backends.openai_backend import (
    OpenAIBackend,
    OpenAIBackendError,
    _make_strict_compliant,
    _response_schema_to_json_schema_format,
    estimated_cost_usd,
)


class _FakeResponse:
    def __init__(self, status_code=200, json_body=None):
        self.status_code = status_code
        self._json_body = json_body

    def json(self):
        if self._json_body is None:
            raise ValueError("no JSON body on this fake response")
        return self._json_body


class _FakeSession:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    def post(self, url, json=None, headers=None, timeout=None):
        self.calls.append({"url": url, "json": json, "headers": headers, "timeout": timeout})
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _backend(session, **overrides):
    kwargs = dict(api_key="sk-fake", max_retries=3, timeout_seconds=5.0, session=session)
    kwargs.update(overrides)
    return OpenAIBackend(**kwargs)


def _ok_body(output_json=None, model="gpt-5-2025-08-07", refusal=None, cached_tokens=None):
    message = {"role": "assistant"}
    if refusal is not None:
        message["refusal"] = refusal
    else:
        message["content"] = json.dumps(output_json) if output_json is not None else "hello"
    usage = {"prompt_tokens": 1000, "completion_tokens": 50}
    if cached_tokens is not None:
        usage["prompt_tokens_details"] = {"cached_tokens": cached_tokens}
    return {
        "id": "chatcmpl_abc",
        "model": model,
        "system_fingerprint": "fp_test",
        "choices": [{"message": message}],
        "usage": usage,
    }


# -- construction / env wiring -----------------------------------------------


def test_missing_api_key_raises_immediately(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(OpenAIBackendError, match="OPENAI_API_KEY"):
        OpenAIBackend()


def test_reads_api_key_from_env(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-from-env")
    backend = OpenAIBackend(session=_FakeSession([_FakeResponse(json_body=_ok_body())]))
    result = backend.generate(system=None, text="hi", images=[], response_schema=None)
    assert result.ok is True


# -- happy path ---------------------------------------------------------------


def test_happy_path_posts_to_chat_completions_with_bearer_auth():
    session = _FakeSession([_FakeResponse(json_body=_ok_body(output_json={"verdict": "fires"}))])
    backend = _backend(session, model="gpt-5-2025-08-07")

    result = backend.generate(
        system="be precise", text="judge this", images=[b"png-bytes"],
        response_schema={"type": "object", "properties": {"verdict": {"type": "string"}}},
    )

    assert isinstance(result, LLMResult)
    assert result.ok is True
    assert result.output_json == {"verdict": "fires"}
    assert result.model == "gpt-5-2025-08-07"
    assert result.usage == {"prompt_tokens": 1000, "completion_tokens": 50, "cached_tokens": 0}

    assert len(session.calls) == 1
    call = session.calls[0]
    assert call["url"] == "https://api.openai.com/v1/chat/completions"
    assert call["headers"]["Authorization"] == "Bearer sk-fake"
    assert call["json"]["model"] == "gpt-5-2025-08-07"
    assert call["json"]["messages"][0] == {"role": "system", "content": "be precise"}
    user_content = call["json"]["messages"][1]["content"]
    assert user_content[0] == {"type": "text", "text": "judge this"}
    assert user_content[1]["type"] == "image_url"
    assert user_content[1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert call["json"]["response_format"]["type"] == "json_schema"
    assert call["json"]["response_format"]["json_schema"]["strict"] is True


def test_no_images_and_no_response_schema_sends_plain_text_only():
    session = _FakeSession([_FakeResponse(json_body=_ok_body())])
    backend = _backend(session)
    backend.generate(system=None, text="free text is fine", images=[], response_schema=None)
    body = session.calls[0]["json"]
    assert "response_format" not in body
    assert body["messages"] == [{"role": "user", "content": [{"type": "text", "text": "free text is fine"}]}]


def test_api_key_is_never_included_in_any_exception_message():
    session = _FakeSession([requests.Timeout("timed out")] * 5)
    backend = _backend(session, max_retries=2, api_key="super-secret-key-value")
    with pytest.raises(OpenAIBackendError) as exc_info:
        backend.generate(system=None, text="x", images=[], response_schema=None)
    assert "super-secret-key-value" not in str(exc_info.value)


# -- model refusal: relayed as LLMResult, not raised -------------------------


def test_model_refusal_is_relayed_as_llm_result_not_raised():
    session = _FakeSession([_FakeResponse(json_body=_ok_body(refusal="cannot assist with that"))])
    backend = _backend(session)
    result = backend.generate(system=None, text="x", images=[], response_schema={"type": "object"})
    assert result.ok is False
    assert "cannot assist with that" in result.error


def test_malformed_json_content_with_response_schema_is_ok_false():
    session = _FakeSession([_FakeResponse(json_body=_ok_body(output_json=None))])
    backend = _backend(session)
    result = backend.generate(system=None, text="judge this", images=[], response_schema={"type": "object"})
    assert result.ok is False
    assert result.output_json is None


# -- retries: timeouts and 5xx only -------------------------------------------


def test_timeout_is_retried_up_to_max_retries_then_raises(monkeypatch):
    monkeypatch.setattr("llm.backends.openai_backend.DEFAULT_BACKOFF_BASE_SECONDS", 0)
    session = _FakeSession([requests.Timeout("t1"), requests.Timeout("t2"), requests.Timeout("t3")])
    backend = _backend(session, max_retries=3)
    with pytest.raises(OpenAIBackendError, match="unreachable"):
        backend.generate(system=None, text="x", images=[], response_schema=None)
    assert len(session.calls) == 3


def test_timeout_succeeds_on_a_later_attempt(monkeypatch):
    monkeypatch.setattr("llm.backends.openai_backend.DEFAULT_BACKOFF_BASE_SECONDS", 0)
    session = _FakeSession([requests.Timeout("t1"), _FakeResponse(json_body=_ok_body())])
    backend = _backend(session, max_retries=3)
    result = backend.generate(system=None, text="x", images=[], response_schema=None)
    assert result.ok is True
    assert len(session.calls) == 2


def test_5xx_is_retried_then_raises_if_never_recovers(monkeypatch):
    monkeypatch.setattr("llm.backends.openai_backend.DEFAULT_BACKOFF_BASE_SECONDS", 0)
    session = _FakeSession([_FakeResponse(status_code=502), _FakeResponse(status_code=503, json_body={"error": {"message": "unavailable"}})])
    backend = _backend(session, max_retries=2)
    with pytest.raises(OpenAIBackendError, match="502|503"):
        backend.generate(system=None, text="x", images=[], response_schema=None)
    assert len(session.calls) == 2


def test_4xx_is_never_retried_and_raises_with_api_error_message():
    session = _FakeSession([_FakeResponse(status_code=401, json_body={"error": {"message": "Incorrect API key provided"}})])
    backend = _backend(session, max_retries=3)
    with pytest.raises(OpenAIBackendError, match="Incorrect API key provided"):
        backend.generate(system=None, text="x", images=[], response_schema=None)
    assert len(session.calls) == 1


def test_default_max_retries_is_one_initial_try_plus_two_retries():
    from llm.backends.openai_backend import DEFAULT_MAX_RETRIES

    assert DEFAULT_MAX_RETRIES == 3  # 1 initial attempt + 2 retries


def test_successful_call_with_no_retries_has_empty_retries_list(monkeypatch):
    monkeypatch.setattr("llm.backends.openai_backend.DEFAULT_BACKOFF_BASE_SECONDS", 0)
    session = _FakeSession([_FakeResponse(json_body=_ok_body())])
    backend = _backend(session, max_retries=3)
    result = backend.generate(system=None, text="x", images=[], response_schema=None)
    assert result.retries == []


def test_successful_call_after_one_retry_logs_the_retry(monkeypatch):
    monkeypatch.setattr("llm.backends.openai_backend.DEFAULT_BACKOFF_BASE_SECONDS", 0)
    session = _FakeSession([requests.Timeout("connection reset"), _FakeResponse(json_body=_ok_body())])
    backend = _backend(session, max_retries=3)
    result = backend.generate(system=None, text="x", images=[], response_schema=None)
    assert len(result.retries) == 1
    assert result.retries[0]["attempt"] == 1
    assert "connection reset" in result.retries[0]["error"]
    assert result.retries[0]["waited_seconds"] is not None


def test_total_failure_exception_carries_the_full_retry_log(monkeypatch):
    monkeypatch.setattr("llm.backends.openai_backend.DEFAULT_BACKOFF_BASE_SECONDS", 0)
    session = _FakeSession([requests.Timeout("t1"), requests.Timeout("t2"), requests.Timeout("t3")])
    backend = _backend(session, max_retries=3)
    with pytest.raises(OpenAIBackendError) as exc_info:
        backend.generate(system=None, text="x", images=[], response_schema=None)
    assert len(exc_info.value.retries) == 3
    assert [r["attempt"] for r in exc_info.value.retries] == [1, 2, 3]
    assert exc_info.value.retries[0]["waited_seconds"] is not None  # retried, so it waited
    assert exc_info.value.retries[-1]["waited_seconds"] is None  # final attempt, never retried again


def test_5xx_total_failure_also_carries_the_retry_log(monkeypatch):
    monkeypatch.setattr("llm.backends.openai_backend.DEFAULT_BACKOFF_BASE_SECONDS", 0)
    session = _FakeSession([_FakeResponse(status_code=502), _FakeResponse(status_code=503, json_body={"error": {"message": "unavailable"}})])
    backend = _backend(session, max_retries=2)
    with pytest.raises(OpenAIBackendError) as exc_info:
        backend.generate(system=None, text="x", images=[], response_schema=None)
    assert len(exc_info.value.retries) == 2


# -- cost estimate ------------------------------------------------------------


def test_estimated_cost_usd_known_model_luna():
    cost = estimated_cost_usd("gpt-5.6-luna", prompt_tokens=1_000_000, completion_tokens=0)
    assert cost == 0.20


def test_estimated_cost_usd_known_model_gpt5():
    # Confirmed by the user -- $1.25/1M input, $10.00/1M output.
    cost = estimated_cost_usd("gpt-5-2025-08-07", prompt_tokens=1_000_000, completion_tokens=0)
    assert cost == 1.25
    cost = estimated_cost_usd("gpt-5-2025-08-07", prompt_tokens=0, completion_tokens=1_000_000)
    assert cost == 10.00


def test_estimated_cost_usd_gpt5_cached_tokens_billed_at_cached_rate():
    # $0.125/1M cached-input -- a distinct, cheaper rate, not a discount
    # on the regular $1.25 rate.
    cost = estimated_cost_usd("gpt-5-2025-08-07", prompt_tokens=1_000_000, completion_tokens=0, cached_tokens=1_000_000)
    assert cost == 0.125


def test_estimated_cost_usd_gpt5_partial_cache_hit_splits_the_rate():
    cost = estimated_cost_usd(
        "gpt-5-2025-08-07", prompt_tokens=1_000_000, completion_tokens=0, cached_tokens=400_000
    )
    # 600,000 uncached @ $1.25/1M + 400,000 cached @ $0.125/1M
    assert cost == round(600_000 * 1.25 / 1_000_000 + 400_000 * 0.125 / 1_000_000, 6)


def test_estimated_cost_usd_cached_tokens_ignored_for_a_model_with_no_cached_rate():
    # Luna has no "cached_input" entry -- every prompt token bills at the
    # regular input rate regardless of cached_tokens, never silently free.
    cost = estimated_cost_usd("gpt-5.6-luna", prompt_tokens=1_000_000, completion_tokens=0, cached_tokens=1_000_000)
    assert cost == 0.20


def test_estimated_cost_usd_unknown_model_is_none():
    assert estimated_cost_usd("some-future-model", 1000, 1000) is None


# -- prompt caching: cached_tokens flows from the API response through ------


def test_cached_tokens_extracted_from_prompt_tokens_details():
    session = _FakeSession([_FakeResponse(json_body=_ok_body(output_json={"verdict": "fires"}, cached_tokens=600))])
    backend = _backend(session)
    result = backend.generate(system=None, text="x", images=[], response_schema={"type": "object", "properties": {"verdict": {"type": "string"}}})
    assert result.usage["cached_tokens"] == 600


def test_cached_tokens_zero_when_response_omits_the_field_entirely():
    session = _FakeSession([_FakeResponse(json_body=_ok_body())])  # no cached_tokens= passed
    backend = _backend(session)
    result = backend.generate(system=None, text="x", images=[], response_schema=None)
    assert result.usage["cached_tokens"] == 0


def test_generate_from_payload_usage_json_includes_cached_tokens_and_cost(payload_dir):
    session = _FakeSession([_FakeResponse(json_body=_ok_body(output_json={"attribute": "asymmetry", "verdict": "no"}, cached_tokens=600))])
    backend = _backend(session, model="gpt-5-2025-08-07")
    backend.generate_from_payload(payload_dir, model="gpt-5-2025-08-07")

    logged = json.load(open(os.path.join(payload_dir, "usage.json"), encoding="utf-8"))
    assert logged["cached_tokens"] == 600
    # 400 uncached @ $1.25/1M + 600 cached @ $0.125/1M + 50 output @ $10/1M
    expected = round(400 * 1.25 / 1_000_000 + 600 * 0.125 / 1_000_000 + 50 * 10.00 / 1_000_000, 6)
    assert logged["estimated_cost_usd"] == expected


# -- temperature / reasoning_effort: omitted unless explicitly passed -------
# GPT-5-family models reject any `temperature` other than their own
# default (1) with a hard 400; confirmed live against both pilot models.


def test_temperature_omitted_from_body_by_default():
    session = _FakeSession([_FakeResponse(json_body=_ok_body())])
    backend = _backend(session)
    backend.generate(system=None, text="x", images=[], response_schema=None)
    assert "temperature" not in session.calls[0]["json"]


def test_temperature_included_when_explicitly_passed():
    session = _FakeSession([_FakeResponse(json_body=_ok_body())])
    backend = _backend(session)
    backend.generate(system=None, text="x", images=[], response_schema=None, temperature=1)
    assert session.calls[0]["json"]["temperature"] == 1


def test_reasoning_effort_omitted_from_body_by_default():
    session = _FakeSession([_FakeResponse(json_body=_ok_body())])
    backend = _backend(session)
    backend.generate(system=None, text="x", images=[], response_schema=None)
    assert "reasoning_effort" not in session.calls[0]["json"]


def test_reasoning_effort_included_when_explicitly_passed():
    session = _FakeSession([_FakeResponse(json_body=_ok_body())])
    backend = _backend(session)
    backend.generate(system=None, text="x", images=[], response_schema=None, reasoning_effort="minimal")
    assert session.calls[0]["json"]["reasoning_effort"] == "minimal"


def test_prompt_cache_key_omitted_from_body_by_default():
    session = _FakeSession([_FakeResponse(json_body=_ok_body())])
    backend = _backend(session)
    backend.generate(system=None, text="x", images=[], response_schema=None)
    assert "prompt_cache_key" not in session.calls[0]["json"]


def test_prompt_cache_key_included_when_explicitly_passed():
    session = _FakeSession([_FakeResponse(json_body=_ok_body())])
    backend = _backend(session)
    backend.generate(system=None, text="x", images=[], response_schema=None, prompt_cache_key="episode_123")
    assert session.calls[0]["json"]["prompt_cache_key"] == "episode_123"


# -- generate_from_payload: reads payload_dir, tiles, writes usage.json ------


@pytest.fixture
def payload_dir(tmp_path):
    from PIL import Image

    d = tmp_path / "payload" / "ep1" / "attribute" / "asymmetry"
    (d / "screenshots").mkdir(parents=True)
    (d / "prompt.txt").write_text("Judge this attribute.", encoding="utf-8")
    (d / "evidence_summary.json").write_text(json.dumps({"attribute": "asymmetry"}), encoding="utf-8")
    (d / "response_schema.json").write_text(json.dumps({"type": "object"}), encoding="utf-8")
    (d / "manifest.json").write_text(
        json.dumps({"role": "attribute", "attribute": "asymmetry", "episode_id": "ep1"}), encoding="utf-8"
    )
    Image.new("RGB", (800, 600), color="white").save(d / "screenshots" / "step_001.png")
    Image.new("RGB", (800, 4200), color="white").save(d / "screenshots" / "step_002.png")
    return str(d)


def test_generate_from_payload_labels_tiles_and_overrides_model(payload_dir):
    session = _FakeSession([_FakeResponse(json_body=_ok_body(output_json={"attribute": "asymmetry", "verdict": "no"}))])
    backend = _backend(session, model="gpt-5-2025-08-07")

    result = backend.generate_from_payload(payload_dir, model="gpt-5.6-luna")
    assert result.ok is True

    call = session.calls[0]
    assert call["json"]["model"] == "gpt-5.6-luna"  # overridden by generate_from_payload's own argument
    assert "temperature" not in call["json"]  # GPT-5-family rejects non-default temperature
    assert call["json"]["reasoning_effort"] == "low"  # default -- matches the PETs artifact's own ChatOpenAI config
    assert call["json"]["max_completion_tokens"] == 20000  # default -- matches their run_openai.py
    sent_text = call["json"]["messages"][1]["content"][0]["text"]
    assert "step_001.png" in sent_text
    assert "step_002.png, tile 1 of" in sent_text
    assert "Judge this attribute." in sent_text

    user_content = call["json"]["messages"][1]["content"]
    image_blocks = [b for b in user_content if b["type"] == "image_url"]
    assert len(image_blocks) >= 3  # 1 untiled + at least 2 tiles for the tall one


def test_generate_from_payload_sends_prompt_cache_key_from_manifest_episode_id(payload_dir):
    # Real finding, running judge_v2 against sharethrough.com/steppingblocks.com:
    # cached_tokens was 0 on every one of 16 pets_pattern calls despite a
    # confirmed byte-identical shared prompt.txt prefix, because OpenAI's
    # automatic caching is load-balanced across replicas and needs this
    # hint to route repeat calls for the same episode to the same one.
    session = _FakeSession([_FakeResponse(json_body=_ok_body(output_json={"attribute": "asymmetry", "verdict": "no"}))])
    backend = _backend(session)
    backend.generate_from_payload(payload_dir, model="gpt-5.6-luna")
    assert session.calls[0]["json"]["prompt_cache_key"] == "ep1"  # manifest.json's own episode_id

    usage = json.load(open(os.path.join(payload_dir, "usage.json"), encoding="utf-8"))
    assert usage["prompt_cache_key"] == "ep1"


def test_generate_from_payload_omits_prompt_cache_key_when_manifest_has_no_episode_id(tmp_path):
    d = tmp_path / "payload" / "ep2" / "coordinator"
    (d / "screenshots").mkdir(parents=True)
    (d / "prompt.txt").write_text("Judge.", encoding="utf-8")
    (d / "evidence_summary.json").write_text("{}", encoding="utf-8")
    (d / "response_schema.json").write_text(json.dumps({"type": "object"}), encoding="utf-8")
    (d / "manifest.json").write_text(json.dumps({"role": "coordinator"}), encoding="utf-8")

    session = _FakeSession([_FakeResponse(json_body=_ok_body(output_json={"pattern_combinations": []}))])
    backend = _backend(session)
    backend.generate_from_payload(str(d), model="gpt-5.6-luna")
    assert "prompt_cache_key" not in session.calls[0]["json"]


def test_generate_from_payload_reasoning_effort_can_be_overridden_to_none(payload_dir):
    session = _FakeSession([_FakeResponse(json_body=_ok_body(output_json={"attribute": "asymmetry", "verdict": "no"}))])
    backend = _backend(session)
    backend.generate_from_payload(payload_dir, model="gpt-5.6-luna", reasoning_effort=None)
    assert "reasoning_effort" not in session.calls[0]["json"]


def test_generate_from_payload_writes_usage_json(payload_dir):
    session = _FakeSession([_FakeResponse(json_body=_ok_body(output_json={"attribute": "asymmetry", "verdict": "no"}, model="gpt-5.6-luna"))])
    backend = _backend(session)
    backend.generate_from_payload(payload_dir, model="gpt-5.6-luna")

    usage_path = os.path.join(payload_dir, "usage.json")
    assert os.path.isfile(usage_path)
    logged = json.load(open(usage_path, encoding="utf-8"))
    assert logged["backend"] == "openai"
    assert logged["model"] == "gpt-5.6-luna"
    assert logged["input_tokens"] == 1000
    assert logged["output_tokens"] == 50
    assert logged["max_completion_tokens"] == 20000
    assert logged["reasoning_effort"] == "low"
    assert logged["estimated_cost_usd"] == pytest.approx(1000 * 0.20 / 1_000_000 + 50 * 1.20 / 1_000_000)
    assert logged["retries"] == []


def test_generate_from_payload_usage_json_includes_retries_on_eventual_success(payload_dir, monkeypatch):
    monkeypatch.setattr("llm.backends.openai_backend.DEFAULT_BACKOFF_BASE_SECONDS", 0)
    session = _FakeSession([requests.Timeout("flaky"), _FakeResponse(json_body=_ok_body(output_json={"attribute": "asymmetry", "verdict": "no"}))])
    backend = _backend(session)
    backend.generate_from_payload(payload_dir, model="gpt-5.6-luna")

    logged = json.load(open(os.path.join(payload_dir, "usage.json"), encoding="utf-8"))
    assert len(logged["retries"]) == 1
    assert "flaky" in logged["retries"][0]["error"]


def test_generate_from_payload_writes_usage_json_even_on_total_failure(payload_dir, monkeypatch):
    # Real bug this closes: before, a call that failed every retry never
    # produced an LLMResult, so usage.json was never written at all --
    # confirmed happening live on a real vrtcal.com attribute/
    # information_hiding call (OpenAI API read-timeout, 3/3 attempts).
    monkeypatch.setattr("llm.backends.openai_backend.DEFAULT_BACKOFF_BASE_SECONDS", 0)
    session = _FakeSession([requests.Timeout("t1"), requests.Timeout("t2"), requests.Timeout("t3")])
    backend = _backend(session, max_retries=3)

    with pytest.raises(OpenAIBackendError):
        backend.generate_from_payload(payload_dir, model="gpt-5.6-luna")

    usage_path = os.path.join(payload_dir, "usage.json")
    assert os.path.isfile(usage_path)
    logged = json.load(open(usage_path, encoding="utf-8"))
    assert logged["ok"] is False
    assert "unreachable" in logged["error"]
    assert len(logged["retries"]) == 3


# -- fix 1: reasoning config parity with the PETs artifact's own ChatOpenAI --
# (PLAN_PETS_COMPARISON.md's fix-1 writeup: their browser-use 0.9.5
# ChatOpenAI/run_openai.py sends reasoning_effort="low" and
# max_completion_tokens=20000 for any "gpt-5"-named model.)


def test_generate_from_payload_reasoning_effort_and_max_tokens_env_overridable(monkeypatch, payload_dir):
    monkeypatch.setenv("OPENAI_REASONING_EFFORT", "medium")
    monkeypatch.setenv("OPENAI_MAX_COMPLETION_TOKENS", "8000")
    session = _FakeSession([_FakeResponse(json_body=_ok_body(output_json={"attribute": "asymmetry", "verdict": "no"}))])
    backend = _backend(session)
    backend.generate_from_payload(payload_dir, model="gpt-5.6-luna")
    body = session.calls[0]["json"]
    assert body["reasoning_effort"] == "medium"
    assert body["max_completion_tokens"] == 8000


def test_generate_from_payload_explicit_max_tokens_overrides_default(payload_dir):
    session = _FakeSession([_FakeResponse(json_body=_ok_body(output_json={"attribute": "asymmetry", "verdict": "no"}))])
    backend = _backend(session)
    backend.generate_from_payload(payload_dir, model="gpt-5.6-luna", max_tokens=1234)
    assert session.calls[0]["json"]["max_completion_tokens"] == 1234


# -- _make_strict_compliant: OpenAI Structured Outputs strict-mode fix -----
# Found via a real, failed judge.py run against wunderkind.co: every one
# of 11 calls (7 attributes + coordinator + 3 pets_family) was rejected
# with a 400 before this fix -- "schema must have a 'type' key" (a bare
# enum/const) and "'required' is required to ... include every key in
# properties" (an optional-for-Anthropic field, e.g. visual_claim_unverified,
# simply absent from "required"). See PLAN_PETS_COMPARISON.md section 11.


def _assert_strict_compliant(node, path="<root>"):
    """Recursively asserts the two real OpenAI constraints that bit us --
    independent of _make_strict_compliant()'s own implementation, so this
    is a real check, not a tautology."""
    if isinstance(node, list):
        for i, item in enumerate(node):
            _assert_strict_compliant(item, f"{path}[{i}]")
        return
    if not isinstance(node, dict):
        return
    if "enum" in node or "const" in node:
        assert "type" in node, f"{path}: has enum/const but no type"
    if isinstance(node.get("properties"), dict):
        assert set(node.get("required") or []) == set(node["properties"]), (
            f"{path}: required {node.get('required')} != properties keys {list(node['properties'])}"
        )
    for key, value in node.items():
        _assert_strict_compliant(value, f"{path}.{key}")


def test_infer_type_from_bare_string_enum():
    schema = _make_strict_compliant({"enum": ["a", "b", "c"]})
    assert schema["type"] == "string"


def test_infer_type_from_const_none():
    schema = _make_strict_compliant({"const": None})
    assert schema["type"] == "null"


def test_infer_type_from_const_string():
    schema = _make_strict_compliant({"const": "asymmetry"})
    assert schema["type"] == "string"


def test_existing_type_is_never_overridden():
    schema = _make_strict_compliant({"type": "integer", "enum": [1, 2, 3]})
    assert schema["type"] == "integer"


def test_required_is_rebuilt_to_cover_every_property():
    schema = _make_strict_compliant({
        "type": "object",
        "required": ["a"],
        "properties": {"a": {"type": "string"}, "b": {"type": "boolean"}},
    })
    assert set(schema["required"]) == {"a", "b"}


def test_additional_properties_defaults_false_on_any_object_node():
    schema = _make_strict_compliant({"type": "object", "properties": {"a": {"type": "string"}}})
    assert schema["additionalProperties"] is False


def test_nested_enum_inside_items_gets_a_type():
    schema = _make_strict_compliant({"type": "array", "items": {"enum": ["x", "y"]}})
    assert schema["items"]["type"] == "string"


def test_does_not_mutate_its_input():
    original = {"type": "object", "required": ["a"], "properties": {"a": {"enum": ["x"]}}}
    _make_strict_compliant(original)
    assert original == {"type": "object", "required": ["a"], "properties": {"a": {"enum": ["x"]}}}


def test_anthropic_shared_schema_builders_are_unaffected():
    # The exact design point of this fix: payload_builder.py's own
    # schema builders (and anything reading response_schema.json
    # directly, e.g. Anthropic's tool conversion) are never touched --
    # only the in-memory copy _response_schema_to_json_schema_format()
    # builds for the OpenAI wire format is tightened.
    from llm.payload_builder import _attribute_response_schema

    schema = _attribute_response_schema("asymmetry")
    assert "visual_claim_unverified" not in schema["required"]  # still optional for Anthropic
    assert "type" not in schema["properties"]["attribute"]  # still bare const

    wire_format = _response_schema_to_json_schema_format(schema)
    _assert_strict_compliant(wire_format["json_schema"]["schema"])
    assert "visual_claim_unverified" not in schema["required"]  # original still untouched after conversion


def test_real_attribute_schema_is_strict_compliant():
    from llm.payload_builder import _attribute_response_schema

    wire_format = _response_schema_to_json_schema_format(_attribute_response_schema("covertness"))
    _assert_strict_compliant(wire_format["json_schema"]["schema"])


def test_real_coordinator_schema_is_strict_compliant():
    from llm.payload_builder import _coordinator_response_schema

    wire_format = _response_schema_to_json_schema_format(_coordinator_response_schema())
    _assert_strict_compliant(wire_format["json_schema"]["schema"])


def test_real_pets_family_schema_is_strict_compliant():
    from llm.payload_builder import _pets_family_response_schema

    wire_format = _response_schema_to_json_schema_format(
        _pets_family_response_schema("sneaking", ["Conflicting Information", "Information Without Context"])
    )
    _assert_strict_compliant(wire_format["json_schema"]["schema"])


def test_real_triage_schema_is_strict_compliant():
    from llm.payload_builder import _triage_response_schema

    wire_format = _response_schema_to_json_schema_format(_triage_response_schema())
    _assert_strict_compliant(wire_format["json_schema"]["schema"])
