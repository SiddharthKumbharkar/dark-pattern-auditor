#!/usr/bin/env python3
"""CLI: run the Stage-2 LLM pass against a labelled COPY of an already
-recorded, already-extracted-evidence-and-attributes episode -- built for
the PETs-comparison pilot's 2x2 design (PLAN_PETS_COMPARISON.md), which
needs to judge the SAME stored episode with two different models
(gpt-5-2025-08-07, a Luna snapshot) without either run clobbering the
other's verdicts.

Unlike auto_audit.py (which runs extract-evidence + run-attributes +
Stage 2 + build-output + report, end to end, on the episode directly),
judge.py assumes extract-evidence and run-attributes have ALREADY run
once against the base episode -- those stages are model-independent (pure
code, no LLM), so there's no reason to recompute them per model label.
judge.py's own job starts after that: copy the episode under a model
label, run Stage 2 against the copy (the 7 attributes + coordinator,
AND -- see PLAN_PETS_COMPARISON.md item A -- the 3 pets_family pattern-
judge calls, one per taxonomy family), write the free, code-only
mechanical-OR ablation alongside it, then compute the copy's own
build-output. One run of this command leaves a labelled copy fully
self-contained: episode.json, payload/<...>/usage.json per call,
storage/<...>/pets_comparison/<family>.json (the LLM judge's own
output) and storage/<...>/pets_comparison_mechanical/<family>.json (the
ablation) all in one place -- nothing else to run manually afterward
except pets_scorer.py once ground truth exists.

Usage:
    python3 judge.py <episode_id> --model <model> --label <label> [--backend openai|anthropic|tcs_gpt4o]

Requires the resolved backend's own credential (see
llm/backends/factory.py's preflight_message()) unless --dry-run. This is
the second command in this tool (after auto_audit.py) that can spend real
money -- --dry-run previews token/image counts per call without calling
the API or spending anything, same convention as auto_audit.py.
"""

import argparse
import json
import os
import sys
from typing import Optional

from dotenv import load_dotenv

from attribute_agents.base import ATTRIBUTES
from auto_audit import _looks_empty, _run_stage2_call
from config.settings import load_config, resolve_path
from journey.episode_copy import EpisodeCopyError, copy_episode_for_label, labelled_episode_id
from journey.episode_output_builder import build_episode_output
from journey.mechanism_verdict_ingest import IngestError
from journey.pets_mapping_builder import (
    ALL_PATTERNS_V2,
    PETS_COMPARISON_MECHANICAL_DIRNAME,
    PETS_FAMILIES,
    compute_mechanical_pattern_result,
    ingest_pets_pattern_response,
    ingest_pets_response,
)
from journey.schema_migration import load_episode, validate_computed_output, validate_mechanism_verdict, validate_v2
from llm.api_client import DEFAULT_MAX_LLM_CALLS_PER_EPISODE, USAGE_LOG_FILENAME, ApiCallError, BudgetExceededError, call_for_judgement
from llm.backends.factory import preflight_message, resolve_backend_name
from llm.payload_builder import PayloadBuildError, build_payload


def _run_pets_family_stage2_call(
    target: str, family: str, model: str, operator: str,
    storage_dir: str, payload_root: str, dry_run: bool, max_attempts: int = 2,
    max_llm_calls: int = DEFAULT_MAX_LLM_CALLS_PER_EPISODE,
) -> bool:
    """The pets_family analog of auto_audit.py's own _run_stage2_call() --
    same build-payload -> call_for_judgement -> ingest shape, but calling
    journey/pets_mapping_builder.py::ingest_pets_response() instead of
    journey/mechanism_verdict_ingest.py::ingest_response() (different
    signature -- family=, not attribute=/role= -- and a different
    storage destination, storage/<episode_id>/pets_comparison/<family>.json,
    not episode.mechanism_verdict.entries). Kept here rather than
    generalizing _run_stage2_call() itself, since the two ingest paths
    genuinely validate and store different shapes -- see
    PLAN_PETS_COMPARISON.md item A."""
    label = f"pets_family/{family}"
    try:
        manifest = build_payload(target, role="pets_family", family=family, storage_dir=storage_dir, payload_root=payload_root)
    except PayloadBuildError as exc:
        print(f"  SKIP {label}: payload build failed -- {exc}")
        return False

    payload_dir = manifest["payload_dir"]
    if dry_run:
        est = manifest["token_estimate"]
        print(f"  DRY-RUN {label}: ~{est['estimated_tokens']} text tokens + {est['screenshot_count']} screenshot(s) -> {model}")
        return True

    response_path = os.path.join(payload_dir, "response.json")
    for attempt in range(1, max_attempts + 1):
        suffix = f" (attempt {attempt}/{max_attempts})" if max_attempts > 1 else ""

        try:
            judgement = call_for_judgement(payload_dir, model=model, max_calls=max_llm_calls)
        except ApiCallError as exc:
            print(f"  FAIL {label}{suffix}: {exc}")
            continue
        except BudgetExceededError:
            raise
        except Exception as exc:  # backend SDK/transport errors
            print(f"  FAIL {label}{suffix}: {type(exc).__name__}: {exc}")
            continue

        with open(response_path, "w", encoding="utf-8") as f:
            json.dump(judgement, f, indent=2)

        ingest_model_name = model
        usage_path = os.path.join(payload_dir, USAGE_LOG_FILENAME)
        if os.path.isfile(usage_path):
            try:
                with open(usage_path, "r", encoding="utf-8") as f:
                    logged_model = json.load(f).get("model")
                if logged_model:
                    ingest_model_name = logged_model
            except (OSError, ValueError):
                pass

        try:
            ingest_pets_response(
                target, family=family, response_file=response_path, model_name=ingest_model_name,
                operator=operator, storage_dir=storage_dir, payload_root=payload_root,
            )
        except IngestError as exc:
            print(f"  REJECTED {label}{suffix}: response failed grounding validation ({len(exc.errors)} error(s)):")
            for error in exc.errors:
                print(f"    - {error}")
            continue

        print(f"  OK   {label}{suffix}")
        return True

    print(f"  GIVING UP on {label} after {max_attempts} attempt(s).")
    return False


def _run_pets_pattern_stage2_call(
    target: str, pattern: str, model: str, operator: str,
    storage_dir: str, payload_root: str, dry_run: bool, max_attempts: int = 2,
    max_llm_calls: int = DEFAULT_MAX_LLM_CALLS_PER_EPISODE,
) -> bool:
    """judge_v2's own analog of _run_pets_family_stage2_call() -- one call
    per PATTERN (role="pets_pattern") instead of per family, per
    PLAN_JUDGE_V2.md item 3. Calls ingest_pets_pattern_response() (which
    itself runs item 4A's mechanical quote verification before writing
    storage/<episode_id>/pets_comparison_v2/<pattern_slug>.json) instead
    of ingest_pets_response()."""
    label = f"pets_pattern/{pattern}"
    try:
        manifest = build_payload(target, role="pets_pattern", pattern=pattern, storage_dir=storage_dir, payload_root=payload_root)
    except PayloadBuildError as exc:
        print(f"  SKIP {label}: payload build failed -- {exc}")
        return False

    payload_dir = manifest["payload_dir"]
    if dry_run:
        est = manifest["token_estimate"]
        print(f"  DRY-RUN {label}: ~{est['estimated_tokens']} text tokens + {est['screenshot_count']} screenshot(s) -> {model}")
        return True

    response_path = os.path.join(payload_dir, "response.json")
    for attempt in range(1, max_attempts + 1):
        suffix = f" (attempt {attempt}/{max_attempts})" if max_attempts > 1 else ""

        try:
            judgement = call_for_judgement(payload_dir, model=model, max_calls=max_llm_calls)
        except ApiCallError as exc:
            print(f"  FAIL {label}{suffix}: {exc}")
            continue
        except BudgetExceededError:
            raise
        except Exception as exc:  # backend SDK/transport errors
            print(f"  FAIL {label}{suffix}: {type(exc).__name__}: {exc}")
            continue

        with open(response_path, "w", encoding="utf-8") as f:
            json.dump(judgement, f, indent=2)

        ingest_model_name = model
        usage_path = os.path.join(payload_dir, USAGE_LOG_FILENAME)
        if os.path.isfile(usage_path):
            try:
                with open(usage_path, "r", encoding="utf-8") as f:
                    logged_model = json.load(f).get("model")
                if logged_model:
                    ingest_model_name = logged_model
            except (OSError, ValueError):
                pass

        try:
            ingest_pets_pattern_response(
                target, pattern=pattern, response_file=response_path, model_name=ingest_model_name,
                operator=operator, storage_dir=storage_dir, payload_root=payload_root,
            )
        except IngestError as exc:
            print(f"  REJECTED {label}{suffix}: response failed grounding validation ({len(exc.errors)} error(s)):")
            for error in exc.errors:
                print(f"    - {error}")
            continue

        print(f"  OK   {label}{suffix}")
        return True

    print(f"  GIVING UP on {label} after {max_attempts} attempt(s).")
    return False


def _write_mechanical_pets_outputs(target: str) -> None:
    """Free, no LLM -- computed from the SAME code-derived verdicts/
    signals every copy already carries, so writing it once per labelled
    copy is redundant-but-harmless (deterministic, identical across
    labels) rather than wrong. Written unconditionally (including on
    --dry-run) since it costs nothing -- see build_pets_output.py, which
    this mirrors for convenience so a single judge.py run leaves every
    copy fully self-contained without a second manual command."""
    episode = load_episode(os.path.join(target, "episode.json"))
    out_dir = os.path.join(target, PETS_COMPARISON_MECHANICAL_DIRNAME)
    os.makedirs(out_dir, exist_ok=True)
    for family in PETS_FAMILIES:
        result = compute_mechanical_pattern_result(episode, family)
        with open(os.path.join(out_dir, f"{family}.json"), "w", encoding="utf-8") as f:
            json.dump(result, f, indent=2)


def _resolve_episode_id(raw: str) -> str:
    """Accepts a bare episode_id, a path to the episode directory, or a
    path to its episode.json -- always resolves to the bare directory
    name, which is what journey/episode_copy.py's copy_episode_for_label()
    (and every downstream path that reads episode.episode_id back out of
    the copy) actually keys on."""
    candidate = raw.rstrip("/")
    if candidate.endswith(".json"):
        candidate = os.path.dirname(candidate)
    return os.path.basename(os.path.normpath(candidate))


def _ensure_base_episode_ready(storage_dir: str, episode_id: str) -> Optional[str]:
    """Returns an error message if the BASE (unlabelled) episode hasn't
    had extract-evidence/run-attributes run against it yet, else None.
    judge.py deliberately does not run those itself -- see module
    docstring -- so a clear, actionable failure here beats a confusing
    PayloadBuildError surfacing later, per-attribute, for the same reason."""
    episode_path = os.path.join(storage_dir, episode_id, "episode.json")
    if not os.path.isfile(episode_path):
        return f"episode not found: {episode_path}"
    episode = load_episode(episode_path)
    if not (episode.get("evidence") or {}).get("extractor_version"):
        return f"episode {episode_id!r} has no evidence yet -- run extract-evidence first."
    if not (episode.get("attributes") or {}).get("results"):
        return f"episode {episode_id!r} has no attribute results yet -- run run-attributes first."
    return None


def main(argv=None) -> int:
    load_dotenv()

    parser = argparse.ArgumentParser(
        description="Run the Stage-2 LLM pass against a labelled copy of an already-extracted episode."
    )
    parser.add_argument("episode", help="episode_id, episode directory, or episode.json path (of the BASE episode)")
    parser.add_argument("--model", required=True, help="Model id for the Stage-2 pass (e.g. gpt-5-2025-08-07)")
    parser.add_argument(
        "--label", required=True,
        help="Distinguishes this model's copy from any other -- the copy is stored as "
             "<episode_id>__<label> under output.root/payload.root, never collides with another label.",
    )
    parser.add_argument(
        "--backend", default=None, choices=("openai", "anthropic", "tcs_gpt4o"),
        help="Overrides LLM_BACKEND for this run only (default: whatever LLM_BACKEND/the factory default already resolves to)",
    )
    parser.add_argument(
        "--judge-version", default="v1", choices=("v1", "v2"),
        help="v1 (default): one pets_family call per family (3 calls), excerpt-only evidence, no "
             "quote verification -- the original, unchanged pipeline. v2: one pets_pattern call per "
             "pattern (8 calls, PLAN_JUDGE_V2.md item 3), full-text evidence for request-flow steps "
             "(item 1), shared-prefix prompt caching (item correction), and item 4A's mechanical "
             "quote verification. Both are kept selectable so the same episode can be judged with "
             "either and compared -- see PLAN_JUDGE_V2.md.",
    )
    parser.add_argument("--operator", default=None, help="Recorded as the ingest operator (default: $DARK_PATTERN_OPERATOR or OS username)")
    parser.add_argument("--dry-run", action="store_true", help="Build payloads and print what would be sent, without calling the API or spending anything")
    parser.add_argument("--max-attempts", type=int, default=2, help="Attempts per attribute/coordinator/pets_family call before giving up (default: 2)")
    parser.add_argument("--max-llm-calls", type=int, default=DEFAULT_MAX_LLM_CALLS_PER_EPISODE, help="Hard cap on real API calls for this labelled copy")
    parser.add_argument("--force-copy", action="store_true", help="Recreate the labelled copy from the current base episode, even if one already exists")
    parser.add_argument(
        "--force-stage2", action="store_true",
        help="Run Stage 2 even when the episode looks empty (goal explicitly abandoned, or a single step) -- see auto_audit.py's _looks_empty()",
    )
    parser.add_argument("--config", default=None, help="Path to config.yaml")
    args = parser.parse_args(argv)

    if args.backend:
        os.environ["LLM_BACKEND"] = args.backend
    resolved_backend = resolve_backend_name()

    if not args.dry_run:
        preflight_error = preflight_message(resolved_backend)
        if preflight_error:
            print(f"FAIL: {preflight_error}")
            print("      (Use --dry-run to preview this run without calling the API.)")
            return 1

    operator = args.operator or os.environ.get("DARK_PATTERN_OPERATOR") or os.environ.get("USER") or "judge"

    cfg = load_config(args.config)
    storage_dir = resolve_path(cfg.output.root)
    payload_root = resolve_path(cfg.payload.root)

    episode_id = _resolve_episode_id(args.episode)
    readiness_error = _ensure_base_episode_ready(storage_dir, episode_id)
    if readiness_error:
        print(f"FAIL: {readiness_error}")
        return 1

    print(f"1/4  copy episode       {episode_id} -> {labelled_episode_id(episode_id, args.label)}")
    try:
        target = copy_episode_for_label(storage_dir, episode_id, args.label, force=args.force_copy)
    except EpisodeCopyError as exc:
        print(f"FAIL: {exc}")
        return 1

    empty_reason = None if (args.dry_run or args.force_stage2) else _looks_empty(load_episode(os.path.join(target, "episode.json")))
    ok_count = 0
    coordinator_ok = False
    pets_pattern_total = len(PETS_FAMILIES) if args.judge_version == "v1" else len(ALL_PATTERNS_V2)
    pets_pattern_ok_count = 0
    if empty_reason:
        print(f"2/4  Stage-2 LLM pass -- SKIPPED: {empty_reason} (use --force-stage2 to run it anyway)")
    else:
        print(f"2/4  Stage-2 LLM pass ({resolved_backend}/{args.model}){' [dry run]' if args.dry_run else ''}")
        try:
            for attribute in ATTRIBUTES:
                if _run_stage2_call(
                    target, "attribute", attribute, args.model, operator, storage_dir, payload_root,
                    args.dry_run, args.max_attempts, args.max_llm_calls,
                ):
                    ok_count += 1
            coordinator_ok = _run_stage2_call(
                target, "coordinator", None, args.model, operator, storage_dir, payload_root,
                args.dry_run, args.max_attempts, args.max_llm_calls,
            )
        except BudgetExceededError as exc:
            print(f"FAIL: {exc}")
            return 1

        print(f"3/4  PETs pattern judge {args.judge_version} ({resolved_backend}/{args.model}){' [dry run]' if args.dry_run else ''}")
        try:
            if args.judge_version == "v1":
                for family in PETS_FAMILIES:
                    if _run_pets_family_stage2_call(
                        target, family, args.model, operator, storage_dir, payload_root,
                        args.dry_run, args.max_attempts, args.max_llm_calls,
                    ):
                        pets_pattern_ok_count += 1
            else:
                for pattern in ALL_PATTERNS_V2:
                    if _run_pets_pattern_stage2_call(
                        target, pattern, args.model, operator, storage_dir, payload_root,
                        args.dry_run, args.max_attempts, args.max_llm_calls,
                    ):
                        pets_pattern_ok_count += 1
        except BudgetExceededError as exc:
            print(f"FAIL: {exc}")
            return 1

    if not args.dry_run:
        _write_mechanical_pets_outputs(target)

    pets_pattern_label = "pets_family" if args.judge_version == "v1" else "pets_pattern"
    if args.dry_run:
        print(
            f"\nDry run complete -- {ok_count}/{len(ATTRIBUTES)} attribute payload(s) buildable, "
            f"coordinator {'buildable' if coordinator_ok else 'not buildable'}, "
            f"{pets_pattern_ok_count}/{pets_pattern_total} {pets_pattern_label} payload(s) buildable. "
            f"No API calls made, nothing spent."
        )
        return 0

    if not empty_reason:
        print(f"    {ok_count}/{len(ATTRIBUTES)} attribute(s) ingested, coordinator {'ingested' if coordinator_ok else 'skipped/rejected'}")
        print(f"    {pets_pattern_ok_count}/{pets_pattern_total} {pets_pattern_label} response(s) ingested")
        print(f"    mechanical-OR ablation written: {os.path.join(target, PETS_COMPARISON_MECHANICAL_DIRNAME)}")

    print(f"4/4  build-output       {target}")
    episode = load_episode(os.path.join(target, "episode.json"))
    computed_output = build_episode_output(episode)
    errors = validate_computed_output(computed_output)
    if errors:
        print(f"FAIL: computed output failed schema validation ({len(errors)} error(s)):")
        for error in errors:
            print(f"  - {error}")
        return 1

    mechanism_verdict = dict(episode.get("mechanism_verdict") or {})
    mechanism_verdict.setdefault("entries", [])
    mechanism_verdict["computed_output"] = computed_output
    mv_errors = validate_mechanism_verdict(mechanism_verdict)
    if mv_errors:
        print(f"FAIL: mechanism_verdict envelope failed schema validation ({len(mv_errors)} error(s)):")
        for error in mv_errors:
            print(f"  - {error}")
        return 1
    episode["mechanism_verdict"] = mechanism_verdict

    v2_errors = validate_v2(episode)
    if v2_errors:
        print(f"FAIL: episode failed v2 validation after build-output ({len(v2_errors)} error(s)):")
        for error in v2_errors:
            print(f"  - {error}")
        return 1

    with open(os.path.join(target, "episode.json"), "w", encoding="utf-8") as f:
        json.dump(episode, f, indent=2)

    overall = computed_output["overall"]
    print()
    print(f"DONE  {target}")
    print(f"  verdict:                   {overall['verdict']}")
    print(f"  coverage_limited:          {overall['coverage_limited']}")
    print(f"  human_review_recommended:  {overall['human_review_recommended']}")
    print(f"  summary: {overall['summary']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
