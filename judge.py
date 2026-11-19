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
label, run Stage 2 against the copy, compute the copy's own build-output.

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
from typing import Dict, Optional

from dotenv import load_dotenv

from attribute_agents.base import ATTRIBUTES
from auto_audit import _looks_empty, _run_stage2_call
from config.settings import load_config, resolve_path
from journey.episode_copy import EpisodeCopyError, copy_episode_for_label, labelled_episode_id
from journey.episode_output_builder import build_episode_output
from journey.schema_migration import load_episode, validate_computed_output, validate_mechanism_verdict, validate_v2
from llm.api_client import DEFAULT_MAX_LLM_CALLS_PER_EPISODE
from llm.backends.factory import preflight_message, resolve_backend_name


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
    parser.add_argument("--operator", default=None, help="Recorded as the ingest operator (default: $DARK_PATTERN_OPERATOR or OS username)")
    parser.add_argument("--dry-run", action="store_true", help="Build payloads and print what would be sent, without calling the API or spending anything")
    parser.add_argument("--max-attempts", type=int, default=2, help="Attempts per attribute/coordinator call before giving up (default: 2)")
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

    print(f"1/3  copy episode       {episode_id} -> {labelled_episode_id(episode_id, args.label)}")
    try:
        target = copy_episode_for_label(storage_dir, episode_id, args.label, force=args.force_copy)
    except EpisodeCopyError as exc:
        print(f"FAIL: {exc}")
        return 1

    empty_reason = None if (args.dry_run or args.force_stage2) else _looks_empty(load_episode(os.path.join(target, "episode.json")))
    ok_count = 0
    coordinator_ok = False
    if empty_reason:
        print(f"2/3  Stage-2 LLM pass -- SKIPPED: {empty_reason} (use --force-stage2 to run it anyway)")
    else:
        print(f"2/3  Stage-2 LLM pass ({resolved_backend}/{args.model}){' [dry run]' if args.dry_run else ''}")
        from llm.api_client import BudgetExceededError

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

    if args.dry_run:
        print(
            f"\nDry run complete -- {ok_count}/{len(ATTRIBUTES)} attribute payload(s) buildable, "
            f"coordinator {'buildable' if coordinator_ok else 'not buildable'}. No API calls made, nothing spent."
        )
        return 0

    if not empty_reason:
        print(f"    {ok_count}/{len(ATTRIBUTES)} attribute(s) ingested, coordinator {'ingested' if coordinator_ok else 'skipped/rejected'}")

    print(f"3/3  build-output       {target}")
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
