"""Direct OpenAI API backend (`requests`, not the `openai` SDK -- see
PLAN_PETS_COMPARISON.md's Decision 1). Added for the PETs-comparison
pilot's `judge` command (judge.py), which needs to run the Stage-2 LLM
pass twice on the same stored episode with two different OpenAI models
(a dated gpt-5 snapshot and a dated Luna snapshot -- see judge.py).

Model id is always an explicit argument (constructor default, or
`generate_from_payload`'s own `model` parameter, exactly like
AnthropicBackend) -- never hardcoded. No call against the real
`/v1/models` or `/v1/chat/completions` endpoint has been made from this
codebase; every test here injects a fake `session`, same convention as
tests/test_tcs_gpt4o_backend.py.
"""

import base64
import json
import os
import time
from typing import Dict, List, Optional

import requests

from llm.backends.base import LLMBackend, LLMResult, read_payload
from llm.image_tiling import tile_screenshot

DEFAULT_BASE_URL = "https://api.openai.com/v1"
DEFAULT_MODEL = "gpt-5-2025-08-07"
DEFAULT_TIMEOUT_SECONDS = 120.0
DEFAULT_MAX_RETRIES = 3
DEFAULT_BACKOFF_BASE_SECONDS = 2.0
_JSON_SCHEMA_NAME = "submit_judgement"

# Matches the PETs-comparison artifact's own reasoning config exactly (see
# PLAN_PETS_COMPARISON.md's fix-1 writeup): their browser-use 0.9.5
# ChatOpenAI treats any model whose name contains "gpt-5" as a reasoning
# model -- it sends reasoning_effort="low" (never "minimal", which isn't
# one of that library's own recognized levels) and their run_openai.py
# sets max_completion_tokens=20000. Both are configurable via env var so a
# real pilot run can override either without a code change.
DEFAULT_REASONING_EFFORT = "low"
DEFAULT_MAX_COMPLETION_TOKENS = 20000

_GENERIC_SYSTEM_MESSAGE = (
    "You are a precise auditing assistant. Respond only via the provided JSON schema."
)

# Published OpenAI per-million-token USD pricing -- confirmed by the user.
# Luna: $0.20 input / $1.20 output (OpenAI's own July 2026 pricing post).
# gpt-5-2025-08-07: $1.25 input / $10.00 output / $0.125 cached-input,
# confirmed by the user (PLAN_JUDGE_V2.md's own cost-estimate follow-up) --
# this codebase's convention throughout (see llm/api_client.py's and
# llm/backends/tcs_gpt4o_backend.py's own price tables) is to let
# estimated_cost_usd come back None for an unpriced model rather than
# invent a number -- see PLAN_PETS_COMPARISON.md's Decision 1 ("confirm
# ... before first real use"); both entries below are now confirmed, not
# invented. "cached_input" is omitted (not 0) for a model with no
# separate cached-input rate -- see estimated_cost_usd's own docstring on
# why that distinction matters.
_PRICE_PER_MTOK_USD = {
    "gpt-5.6-luna": {"input": 0.20, "output": 1.20},
    "gpt-5-2025-08-07": {"input": 1.25, "output": 10.00, "cached_input": 0.125},
}


_UNSET = object()  # distinct from None -- see generate_from_payload()'s own docstring


class OpenAIBackendError(RuntimeError):
    """The OpenAI API call failed for a reason that isn't a model-side
    refusal -- a non-2xx response after transport retries are exhausted,
    or malformed JSON surviving the one repair retry.

    `retries` carries the same per-attempt log _post() builds up (see
    its own docstring) even on total failure, so a caller that catches
    this can still write a usage.json recording that retries were
    attempted at all -- without it, a fully-failed call left zero trace
    anywhere (confirmed: a real vrtcal.com attribute/information_hiding
    call failed this way with no usage.json at all)."""

    def __init__(self, message: str, retries: Optional[List[Dict]] = None):
        super().__init__(message)
        self.retries: List[Dict] = retries or []


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    return float(raw) if raw else default


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    return int(raw) if raw else default


def _env_str(name: str, default: str) -> str:
    raw = os.environ.get(name)
    return raw if raw else default


def _price_for_model(model: Optional[str]) -> Optional[Dict[str, float]]:
    if not model:
        return None
    return _PRICE_PER_MTOK_USD.get(model)


def estimated_cost_usd(
    model: Optional[str], prompt_tokens: int, completion_tokens: int, cached_tokens: int = 0
) -> Optional[float]:
    """`cached_tokens` (from the API's own `usage.prompt_tokens_details.
    cached_tokens`, a subset of `prompt_tokens`, never additional) is
    billed at `prices["cached_input"]` when the model has one -- a
    distinct, cheaper rate (e.g. gpt-5-2025-08-07's $0.125 vs $1.25
    regular input), not a discount applied to the same rate. A model
    with no "cached_input" entry (e.g. Luna) bills every prompt token at
    the regular input rate regardless of `cached_tokens` -- this is NOT
    the same as passing cached_tokens=0 for a model that DOES have the
    rate, which would correctly bill the full (uncached) amount for a
    call that happened to get zero cache hits."""
    prices = _price_for_model(model)
    if not prices:
        return None
    cached_tokens = min(cached_tokens, prompt_tokens)
    cached_rate = prices.get("cached_input")
    if cached_rate is not None and cached_tokens:
        uncached_tokens = prompt_tokens - cached_tokens
        prompt_cost = uncached_tokens * prices["input"] + cached_tokens * cached_rate
    else:
        prompt_cost = prompt_tokens * prices["input"]
    cost = (prompt_cost + completion_tokens * prices["output"]) / 1_000_000
    return round(cost, 6)


def _infer_type_from_enum(values: List) -> object:
    types = set()
    for v in values:
        if isinstance(v, bool):
            types.add("boolean")
        elif isinstance(v, str):
            types.add("string")
        elif isinstance(v, int):
            types.add("integer")
        elif isinstance(v, float):
            types.add("number")
        elif v is None:
            types.add("null")
    return next(iter(types)) if len(types) == 1 else sorted(types)


def _infer_type_from_const(value: object) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, str):
        return "string"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    return "string"


def _make_strict_compliant(node):
    """Recursively tightens a hand-written response_schema.json into the
    shape OpenAI's Structured Outputs `strict: true` mode actually
    requires -- stricter than plain JSON Schema, which both
    llm/payload_builder.py's shared schemas and Anthropic's own tool-use
    conversion already satisfy as-is (see llm/api_client.py::
    response_schema_to_tool, which needs none of this). Two real gaps
    found making the first real OpenAI call against a non-trivial schema
    (PLAN_PETS_COMPARISON.md section 11's wunderkind.co run -- every
    single call failed with a 400 before this fix):
      1. every node needs an explicit "type", even one that already has
         "enum" or "const" (OpenAI's own real error: "schema must have a
         'type' key") -- inferred here from the enum/const value(s).
      2. every object's "required" must list EVERY key in "properties",
         with no exceptions -- OpenAI's own notion of "optional" is
         "nullable and still required", not "absent from required".
    Applied ONLY to the OpenAI wire format, in-memory, here -- the
    shared response_schema.json on disk and Anthropic's own tool
    conversion are UNCHANGED (a field genuinely optional for Anthropic,
    e.g. the attribute role's own visual_claim_unverified, stays
    optional there -- see tests/test_payload_builder.py's own
    documented Issue 4; OpenAI still gets a 100%-compliant schema,
    just a stricter-shaped copy of the same one). Never mutates its
    input -- returns a new structure throughout."""
    if isinstance(node, list):
        return [_make_strict_compliant(item) for item in node]
    if not isinstance(node, dict):
        return node

    result = {k: _make_strict_compliant(v) for k, v in node.items()}

    if "type" not in result:
        if "enum" in result:
            result["type"] = _infer_type_from_enum(result["enum"])
        elif "const" in result:
            result["type"] = _infer_type_from_const(result["const"])

    if isinstance(result.get("properties"), dict):
        result.setdefault("additionalProperties", False)
        result["required"] = list(result["properties"].keys())

    return result


def _response_schema_to_json_schema_format(response_schema: Dict) -> Dict:
    """response_schema.json is already a JSON Schema object -- OpenAI's
    Structured Outputs (`response_format: {"type": "json_schema", ...}`)
    takes exactly that shape under its own "schema" key. Mirrors
    llm/api_client.py::response_schema_to_tool's stripping of the
    top-level $schema/title/description keys (not part of the target
    shape), kept as a separate small function here rather than imported
    -- the target wrapper shape is different enough (Anthropic tool
    input_schema vs. OpenAI response_format) that sharing one function
    would need its own branching, which is more confusing than the few
    duplicated lines. _make_strict_compliant() does the actual
    OpenAI-strict-mode tightening (see its own docstring)."""
    schema = {k: v for k, v in response_schema.items() if k not in ("$schema", "title", "description")}
    schema = _make_strict_compliant(schema)
    schema.setdefault("additionalProperties", False)
    return {
        "type": "json_schema",
        "json_schema": {"name": _JSON_SCHEMA_NAME, "strict": True, "schema": schema},
    }


class OpenAIBackend(LLMBackend):
    def __init__(
        self,
        api_key: Optional[str] = None,
        model: str = DEFAULT_MODEL,
        base_url: Optional[str] = None,
        timeout_seconds: Optional[float] = None,
        max_retries: Optional[int] = None,
        session: Optional[object] = None,
    ):
        self._api_key = api_key or os.environ.get("OPENAI_API_KEY")
        self._model = model
        self._base_url = (base_url or os.environ.get("OPENAI_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        self._timeout = (
            timeout_seconds if timeout_seconds is not None else _env_float("OPENAI_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS)
        )
        self._max_retries = (
            max_retries if max_retries is not None else _env_int("OPENAI_MAX_RETRIES", DEFAULT_MAX_RETRIES)
        )
        # Injectable for tests -- must expose a requests-shaped
        # .post(url, json=, headers=, timeout=) -> Response. No real
        # network call is made anywhere in this codebase's test suite.
        self._session = session or requests
        self._last_retries: List[Dict] = []

        if not self._api_key:
            raise OpenAIBackendError("OPENAI_API_KEY is not set -- see .env.example.")

    def _post(self, body: Dict) -> "requests.Response":
        """Retries a transient network error or 5xx up to
        `self._max_retries` TOTAL attempts (default 3 -- i.e. 1 initial
        try + 2 retries, exponential backoff: 2s then 4s). Every retried
        attempt (failed, not the eventual success/final failure) is
        appended to `self._last_retries` as it happens, so a caller can
        read it off this instance regardless of whether _post() itself
        ultimately returns a response or raises -- see
        OpenAIBackendError's own `retries` attribute for the raise path,
        and generate()'s own use of `self._last_retries` for the success
        path. Reset at the start of every call, never accumulated across
        calls."""
        url = f"{self._base_url}/chat/completions"
        headers = {"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"}
        last_exc: Optional[Exception] = None
        retries: List[Dict] = []
        self._last_retries = retries
        for attempt in range(1, self._max_retries + 1):
            try:
                response = self._session.post(url, json=body, headers=headers, timeout=self._timeout)
            except (requests.ConnectionError, requests.Timeout) as exc:
                last_exc = exc
                if attempt < self._max_retries:
                    wait_seconds = DEFAULT_BACKOFF_BASE_SECONDS * (2 ** (attempt - 1))
                    retries.append({"attempt": attempt, "error": f"{type(exc).__name__}: {exc}", "waited_seconds": wait_seconds})
                    time.sleep(wait_seconds)
                    continue
                retries.append({"attempt": attempt, "error": f"{type(exc).__name__}: {exc}", "waited_seconds": None})
                raise OpenAIBackendError(f"OpenAI API unreachable after {attempt} attempt(s): {exc}", retries=retries) from exc

            if response.status_code >= 500:
                last_exc = OpenAIBackendError(f"OpenAI API returned {response.status_code}")
                if attempt < self._max_retries:
                    wait_seconds = DEFAULT_BACKOFF_BASE_SECONDS * (2 ** (attempt - 1))
                    retries.append({"attempt": attempt, "error": str(last_exc), "waited_seconds": wait_seconds})
                    time.sleep(wait_seconds)
                    continue
                retries.append({"attempt": attempt, "error": str(last_exc), "waited_seconds": None})
                last_exc.retries = retries
                raise last_exc

            return response  # 2xx/4xx: not retried -- caller interprets it (incl. an invalid-key 401)

        final_exc = last_exc or OpenAIBackendError("OpenAI API call failed for an unknown reason")
        if isinstance(final_exc, OpenAIBackendError):
            final_exc.retries = retries
        raise final_exc

    def _parse_response(self, response: "requests.Response") -> Dict:
        try:
            body = response.json()
        except ValueError as exc:
            raise OpenAIBackendError(
                f"OpenAI API response body wasn't valid JSON (status={response.status_code}): {exc}"
            ) from exc
        if response.status_code >= 400:
            error = (body.get("error") or {}) if isinstance(body, dict) else {}
            raise OpenAIBackendError(
                f"OpenAI API returned {response.status_code}: {error.get('message') or body}"
            )
        return body

    def generate(
        self,
        *,
        system: Optional[str],
        text: str,
        images: List[bytes],
        response_schema: Optional[Dict],
        temperature: Optional[float] = None,
        reasoning_effort: Optional[str] = None,
        seed: Optional[int] = None,
        prompt_id: Optional[str] = None,
        max_tokens: Optional[int] = None,
        prompt_cache_key: Optional[str] = None,
    ) -> LLMResult:
        """`temperature`/`reasoning_effort` default to omitted-from-body
        (None), not a hardcoded value. Confirmed live against both pilot
        models (see PLAN_PETS_COMPARISON.md's Decision 1 follow-up): every
        GPT-5-family chat-completions model rejects any `temperature`
        other than its own default (1) with a hard 400, so forcing 0.0
        here unconditionally broke every real call. `reasoning_effort` is
        a separate, orthogonal knob -- passing "minimal" is what actually
        fixes the other live finding (gpt-5-2025-08-07 silently burning
        its entire max_completion_tokens budget on hidden reasoning before
        emitting any visible JSON); omitted by default here because this
        is a generic chat-completions wrapper and not every caller/model
        should assume it's supported -- generate_from_payload sets it.

        prompt_cache_key: OpenAI's automatic prefix caching is best-effort
        and load-balanced across backend replicas -- without this hint,
        two calls sharing a long identical prefix (e.g. judge_v2's 8
        pets_pattern calls per episode, PLAN_JUDGE_V2.md's caching
        correction) can land on different machines and silently miss the
        cache every time, which is exactly what a real run against
        sharethrough.com/steppingblocks.com showed (cached_tokens=0 on
        all 16 pets_pattern calls across both episodes, despite their
        prompt.txt being confirmed byte-identical on disk). Set to a
        value stable across the calls that should share a cache (this
        project uses the episode_id -- generate_from_payload sets it from
        manifest.json) to bias OpenAI's routing toward the same replica."""
        messages: List[Dict] = []
        if system:
            messages.append({"role": "system", "content": system})

        content: List[Dict] = [{"type": "text", "text": text}]
        for image_bytes in images:
            data_url = "data:image/png;base64," + base64.standard_b64encode(image_bytes).decode("ascii")
            content.append({"type": "image_url", "image_url": {"url": data_url}})
        messages.append({"role": "user", "content": content})

        body: Dict = {"model": self._model, "messages": messages}
        if temperature is not None:
            body["temperature"] = temperature
        if reasoning_effort is not None:
            body["reasoning_effort"] = reasoning_effort
        if max_tokens is not None:
            body["max_completion_tokens"] = max_tokens
        if seed is not None:
            body["seed"] = seed
        if response_schema is not None:
            body["response_format"] = _response_schema_to_json_schema_format(response_schema)
        if prompt_cache_key is not None:
            body["prompt_cache_key"] = prompt_cache_key

        parsed = self._parse_response(self._post(body))

        choice = (parsed.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        refusal = message.get("refusal")
        content_text = message.get("content") or ""

        output_json = None
        if response_schema is not None and not refusal:
            try:
                output_json = json.loads(content_text) if content_text else None
            except json.JSONDecodeError:
                output_json = None

        usage = parsed.get("usage") or {}
        ok = (not refusal) and ((output_json is not None) if response_schema is not None else True)
        error = None
        if refusal:
            error = f"model refused: {refusal}"
        elif response_schema is not None and output_json is None:
            error = "model did not return valid JSON for the requested response_format"

        return LLMResult(
            ok=ok,
            output_text=content_text,
            output_json=output_json,
            model=parsed.get("model", self._model),
            system_fingerprint=parsed.get("system_fingerprint"),
            usage={
                "prompt_tokens": usage.get("prompt_tokens", 0),
                "completion_tokens": usage.get("completion_tokens", 0),
                # The API's own prefix-cache hit count for this call (a
                # subset of prompt_tokens, never additional) -- 0 both
                # when nothing was cached AND when the API response
                # simply doesn't include this field at all (an older
                # endpoint, or a model that doesn't support caching);
                # there is no way to tell those two apart from this
                # field alone, which is fine for cost estimation (both
                # correctly bill every prompt token at the regular rate).
                "cached_tokens": (usage.get("prompt_tokens_details") or {}).get("cached_tokens", 0),
            },
            request_id=parsed.get("id"),
            error=error,
            retries=self._last_retries,
        )

    def generate_from_payload(
        self,
        payload_dir: str,
        model: str,
        max_tokens: object = _UNSET,
        reasoning_effort: object = _UNSET,
    ) -> LLMResult:
        """`model` overrides this instance's own default for this one
        call -- mirrors AnthropicBackend.generate_from_payload exactly, so
        judge.py (which constructs one backend instance and calls this
        once per attribute/coordinator payload) can pass the pilot's
        --model straight through without constructing a new backend per
        call.

        reasoning_effort defaults to "low" and max_tokens (sent as
        max_completion_tokens) defaults to 20000 -- matching, not just
        approximating, the PETs-comparison artifact's own reasoning
        config: their browser-use 0.9.5 ChatOpenAI treats any model whose
        name contains "gpt-5" as a reasoning model, sending
        reasoning_effort="low" (their library has no "minimal" level --
        this codebase's prior default was never actually comparable to
        what the artifact itself sends), and their run_openai.py sets
        max_completion_tokens=20000 unconditionally. Both defaults are
        module-level constants (DEFAULT_REASONING_EFFORT/
        DEFAULT_MAX_COMPLETION_TOKENS above), each overridable via
        OPENAI_REASONING_EFFORT/OPENAI_MAX_COMPLETION_TOKENS, so a real
        pilot run never has to pass either explicitly. Still confirmed
        safe against the hidden-reasoning-budget failure mode found
        earlier this session (see PLAN_PETS_COMPARISON.md section 8):
        gpt-5-2025-08-07's hidden reasoning tokens come out of this same
        budget, and 20000 is a much larger budget than the 8000 that was
        already enough headroom at reasoning_effort="minimal"; "low" is
        a strictly larger reasoning budget than "minimal" so the same
        headroom math applies with more margin, not less -- not yet
        confirmed with a real call (see the real per-model verification
        this fix's own plan-doc entry still needs before any site is
        recorded). temperature is intentionally never set here (omitted
        -> body omits it): every GPT-5-family model rejects any value
        other than its own default (1).

        Screenshots are tiled the same way llm/backends/tcs_gpt4o_backend.py
        tiles them for GPT-4o (see llm/image_tiling.py's module docstring)
        -- a conservative, DISCLOSED assumption that a long full-page
        screenshot would similarly defeat GPT-5-family vision on
        aggressive downscaling, not a confirmed fact about gpt-5-2025-08-07
        or the Luna snapshot specifically. Revisit once a real call has
        actually been made (see PLAN_PETS_COMPARISON.md's Decision 1).

        max_tokens/reasoning_effort each default to the sentinel _UNSET
        (not a baked-in literal), resolved HERE via _env_int/_env_str so a
        caller that never passes either picks up OPENAI_MAX_COMPLETION_TOKENS/
        OPENAI_REASONING_EFFORT if set in the environment at CALL time, not
        just at import time. Passing reasoning_effort=None explicitly still
        means "omit it from the body" (see generate()'s own contract) --
        _UNSET and None are deliberately distinct sentinels so "not
        specified" and "specified as nothing" don't collide."""
        if max_tokens is _UNSET:
            max_tokens = _env_int("OPENAI_MAX_COMPLETION_TOKENS", DEFAULT_MAX_COMPLETION_TOKENS)
        if reasoning_effort is _UNSET:
            reasoning_effort = _env_str("OPENAI_REASONING_EFFORT", DEFAULT_REASONING_EFFORT)

        prompt_text, evidence_summary_text, response_schema, screenshot_paths, prompt_id = read_payload(payload_dir)

        images: List[bytes] = []
        listing_lines: List[str] = []
        for path in screenshot_paths:
            with open(path, "rb") as f:
                raw = f.read()
            page_label = os.path.basename(path)
            for tile in tile_screenshot(raw):
                images.append(tile.png_bytes)
                position = len(images)
                if tile.total > 1:
                    listing_lines.append(
                        f"  image {position}: {page_label}, tile {tile.index + 1} of {tile.total} "
                        f"(y={tile.y_offset}-{tile.y_offset + tile.height})"
                    )
                else:
                    listing_lines.append(f"  image {position}: {page_label}")

        text = prompt_text + "\n\nevidence_summary.json:\n" + evidence_summary_text
        if listing_lines:
            text += "\n\nImages are attached in this exact order:\n" + "\n".join(listing_lines)

        prompt_cache_key = None
        manifest_path = os.path.join(payload_dir, "manifest.json")
        if os.path.isfile(manifest_path):
            with open(manifest_path, "r", encoding="utf-8") as f:
                prompt_cache_key = json.load(f).get("episode_id")

        self._model = model
        try:
            result = self.generate(
                system=_GENERIC_SYSTEM_MESSAGE, text=text, images=images, response_schema=response_schema,
                max_tokens=max_tokens, reasoning_effort=reasoning_effort, prompt_id=prompt_id,
                prompt_cache_key=prompt_cache_key,
            )
        except OpenAIBackendError as exc:
            # Real bug this closes: a call that failed ALL retries never
            # returned an LLMResult at all, so _write_run_log() below
            # never ran -- a fully-failed call left ZERO trace in
            # usage.json, even though retries (see OpenAIBackendError's
            # own `retries` attribute) genuinely happened. Still re-
            # raises unchanged -- callers (judge.py's own --max-attempts
            # retry loop) keep their existing behavior.
            self._write_run_log(
                payload_dir, None, max_tokens=max_tokens, reasoning_effort=reasoning_effort,
                failure_error=str(exc), failure_retries=exc.retries, prompt_cache_key=prompt_cache_key,
            )
            raise
        self._write_run_log(
            payload_dir, result, max_tokens=max_tokens, reasoning_effort=reasoning_effort,
            prompt_cache_key=prompt_cache_key,
        )
        return result

    def _write_run_log(
        self,
        payload_dir: str,
        result: Optional[LLMResult],
        max_tokens: Optional[int],
        reasoning_effort: Optional[str],
        failure_error: Optional[str] = None,
        failure_retries: Optional[List[Dict]] = None,
        prompt_cache_key: Optional[str] = None,
    ) -> None:
        from llm.api_client import USAGE_LOG_FILENAME  # same filename as every other backend, OpenAI-shaped contents

        if result is None:
            # The call never produced a response at all (every retry
            # exhausted) -- usage/tokens are genuinely unknown, but the
            # retry history itself is real and worth recording.
            log = {
                "backend": "openai",
                "model": self._model,
                "ok": False,
                "error": failure_error,
                "retries": failure_retries or [],
                "prompt_cache_key": prompt_cache_key,
            }
            with open(os.path.join(payload_dir, USAGE_LOG_FILENAME), "w", encoding="utf-8") as f:
                json.dump(log, f, indent=2)
            return

        prompt_tokens = result.usage.get("prompt_tokens", 0)
        completion_tokens = result.usage.get("completion_tokens", 0)
        cached_tokens = result.usage.get("cached_tokens", 0)
        log = {
            "backend": "openai",
            "model": result.model,
            "system_fingerprint": result.system_fingerprint,
            "input_tokens": prompt_tokens,
            "output_tokens": completion_tokens,
            "cached_tokens": cached_tokens,
            # Recorded on every call (not just when unexpected) so a usage.json
            # file alone is enough to audit which reasoning config a real
            # pilot run actually sent -- see PLAN_PETS_COMPARISON.md's fix-1
            # writeup on why these two values specifically need to match the
            # PETs artifact's own run_openai.py.
            "max_completion_tokens": max_tokens,
            "reasoning_effort": reasoning_effort,
            "request_id": result.request_id,
            "ok": result.ok,
            "error": result.error,
            "estimated_cost_usd": estimated_cost_usd(result.model, prompt_tokens, completion_tokens, cached_tokens),
            "retries": result.retries,
            "prompt_cache_key": prompt_cache_key,
        }
        with open(os.path.join(payload_dir, USAGE_LOG_FILENAME), "w", encoding="utf-8") as f:
            json.dump(log, f, indent=2)
