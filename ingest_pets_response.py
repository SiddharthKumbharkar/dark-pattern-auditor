#!/usr/bin/env python3
"""CLI: ingest a manually-pasted (or judge.py-automated) PETs-comparison
pattern-judge response.json for one episode/family.

Usage:
    python3 ingest_pets_response.py <episode_id> --family sneaking --file response.json \\
        --model "claude-opus-4-8" --operator "sid"

Validates response.json against the exact response_schema.json build-payload
wrote (payload/<episode_id>/pets_family/<family>/), rejects a page_url that
doesn't match a real step in this episode, rejects any visual claim (this
role's schema has no visual_claim_unverified escape hatch), mechanically
attaches observed_submission_methods/meets_two_method_requirement/
form_fields (never asked of the model), and writes the result as
storage/<episode_id>/pets_comparison/<family>.json. Re-ingesting the same
(episode, family) replaces the prior file rather than erroring.
"""

import argparse
import os
import sys

from config.settings import load_config, resolve_path
from journey.mechanism_verdict_ingest import IngestError
from journey.pets_mapping_builder import PETS_FAMILIES, ingest_pets_response


def _resolve_target(raw: str, storage_dir: str) -> str:
    if os.path.exists(raw):
        return raw
    candidate = os.path.join(storage_dir, raw)
    if os.path.isdir(candidate):
        return candidate
    return raw


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Ingest a pets_family response.json into storage/<episode_id>/pets_comparison/<family>.json."
    )
    parser.add_argument("episode", help="episode_id, episode directory, or episode.json path")
    parser.add_argument("--family", choices=PETS_FAMILIES, required=True)
    parser.add_argument("--file", dest="response_file", required=True, help="Path to the pasted response.json")
    parser.add_argument("--model", dest="model_name", required=True, help="Which model produced this response")
    parser.add_argument("--operator", required=True, help="Who is ingesting this response")
    parser.add_argument("--payload-dir", default=None, help="Override payload.root from config.yaml for this run")
    parser.add_argument("--config", default=None, help="Path to config.yaml")
    args = parser.parse_args(argv)

    cfg = load_config(args.config)
    storage_dir = resolve_path(cfg.output.root)
    payload_root = args.payload_dir or resolve_path(cfg.payload.root)
    target = _resolve_target(args.episode, storage_dir)

    try:
        result = ingest_pets_response(
            target,
            family=args.family,
            response_file=args.response_file,
            model_name=args.model_name,
            operator=args.operator,
            storage_dir=storage_dir,
            payload_root=payload_root,
        )
    except IngestError as exc:
        print(f"FAIL: response.json rejected ({len(exc.errors)} error(s)):")
        for error in exc.errors:
            print(f"  - {error}")
        return 1
    except (ValueError, FileNotFoundError) as exc:
        print(f"FAIL: {exc}")
        return 1

    print(f"OK   ingested family={args.family} for {target}")
    for match in result["dark_patterns_detected"]:
        print(f"  {match['status']:>9}  {match['pattern_name']}  (confidence={match['matching_confidence']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
