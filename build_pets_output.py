#!/usr/bin/env python3
"""CLI: compute the mechanical-OR ablation output for one episode/family
(pure code, no LLM, free), and report whether an LLM pattern-judge
response has already been ingested alongside it.

Usage:
    python3 build_pets_output.py <episode_id> --family sneaking
    python3 build_pets_output.py <episode_id> --family interface_interference
    python3 build_pets_output.py <episode_id> --family obstruction

Writes storage/<episode_id>/pets_comparison_mechanical/<family>.json --
the DarkPatternRunResult-shaped mechanical-OR baseline (see
journey/pets_mapping_builder.py and PLAN_PETS_COMPARISON.md item A). The
LLM judge's own output (storage/<episode_id>/pets_comparison/<family>.json)
is written separately by ingest_pets_response.py; this command never
overwrites or depends on that file, only reports whether it exists.
"""

import argparse
import json
import os
import sys

from config.settings import load_config, resolve_path
from journey.pets_mapping_builder import (
    PETS_COMPARISON_DIRNAME,
    PETS_COMPARISON_MECHANICAL_DIRNAME,
    PETS_FAMILIES,
    compute_mechanical_pattern_result,
)
from journey.schema_migration import load_episode
from recorder.interactive_v2 import EPISODE_FILENAME


def _resolve_target(raw: str, storage_dir: str) -> str:
    if os.path.exists(raw):
        return raw
    candidate = os.path.join(storage_dir, raw)
    if os.path.isdir(candidate):
        return candidate
    return raw


def _resolve_episode_json_path(path: str) -> str:
    if os.path.isdir(path):
        return os.path.join(path, EPISODE_FILENAME)
    return path


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Compute the mechanical-OR ablation output for one episode/family (free, no LLM)."
    )
    parser.add_argument("episode", help="episode_id, episode directory, or episode.json path")
    parser.add_argument("--family", choices=PETS_FAMILIES, required=True)
    parser.add_argument("--config", default=None, help="Path to config.yaml")
    args = parser.parse_args(argv)

    cfg = load_config(args.config)
    storage_dir = resolve_path(cfg.output.root)
    target = _resolve_target(args.episode, storage_dir)
    episode_json_path = _resolve_episode_json_path(target)

    if not (os.path.isfile(episode_json_path)):
        print(f"FAIL: episode not found: {episode_json_path}")
        return 1

    episode = load_episode(episode_json_path)
    episode_dir = os.path.dirname(episode_json_path)

    try:
        mechanical = compute_mechanical_pattern_result(episode, args.family)
    except Exception as exc:  # noqa: BLE001 -- surfaced as a clean CLI failure, not a traceback
        print(f"FAIL: could not compute mechanical-OR output -- {exc}")
        return 1

    out_dir = os.path.join(episode_dir, PETS_COMPARISON_MECHANICAL_DIRNAME)
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"{args.family}.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(mechanical, f, indent=2)

    print(f"OK   {out_path}")
    for match in mechanical["dark_patterns_detected"]:
        print(f"  {match['status']:>9}  {match['pattern_name']}  (confidence={match['matching_confidence']})")

    llm_path = os.path.join(episode_dir, PETS_COMPARISON_DIRNAME, f"{args.family}.json")
    if os.path.isfile(llm_path):
        print(f"\nLLM pattern-judge output already ingested: {llm_path}")
    else:
        print(
            f"\nNo LLM pattern-judge response ingested yet for family={args.family!r} -- only the "
            f"mechanical-OR baseline above was written. To add it:\n"
            f"  python3 build_payload.py {args.episode} --role pets_family --family {args.family}\n"
            f"  python3 ingest_pets_response.py {args.episode} --family {args.family} --file response.json "
            f'--model "<model name>" --operator "<your name>"'
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
