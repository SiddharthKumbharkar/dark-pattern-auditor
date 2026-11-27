#!/usr/bin/env python3
"""CLI: score one (tool, model) run against a hand-labelled ground-truth
CSV (see PLAN_PETS_COMPARISON.md section 6a for the exact CSV format and
metric definitions).

Usage:
    # our tool's LLM pattern judge, one model label
    python3 pets_scorer.py ground_truth.csv --tool ours --model gpt5

    # our tool's mechanical-OR ablation (no model -- see journey/pets_scorer.py)
    python3 pets_scorer.py ground_truth.csv --tool ours-mechanical

    # the PETs artifact's own output
    python3 pets_scorer.py ground_truth.csv --tool theirs --model gpt-5 \\
        --agent-output "/Users/you/Pets Tool/agentic-dark-pattern-audits/agent_output"

    # accumulate every run scored so far into one combined report
    python3 pets_scorer.py ground_truth.csv --tool ours --model luna --out report.json

Sites are read directly from the ground-truth CSV's own "site" column --
every (tool, model) run is scored against exactly the same site set, so
there is nothing else to pass. --out accumulates idempotently: re-scoring
the same (tool, model) replaces its prior entry in the combined report
rather than duplicating it.
"""

import argparse
import json
import os
import sys

from config.settings import load_config, resolve_path
from journey.pets_scorer import (
    ScorerError,
    compute_our_coverage,
    compute_our_mechanical_coverage,
    compute_our_pattern_coverage,
    compute_their_coverage,
    ground_truth_sites,
    load_ground_truth,
    load_our_mechanical_results,
    load_our_pattern_results,
    load_our_results,
    load_their_results,
    score,
)

_REPORT_KEY_MECHANICAL = "ours-mechanical"


def _report_key(tool: str, model: str, judge_version: str = "v1") -> str:
    if tool == "ours-mechanical":
        return tool
    suffix = f":{judge_version}" if (tool == "ours" and judge_version == "v2") else ""
    return f"{tool}:{model}{suffix}"


def _print_report(label: str, report: dict) -> None:
    print(f"\n=== {label} ===")
    for family, metrics in report["per_family"].items():
        p = f"{metrics['precision']:.2f}" if metrics["precision"] is not None else "n/a"
        r = f"{metrics['recall']:.2f}" if metrics["recall"] is not None else "n/a"
        f1 = f"{metrics['f1']:.2f}" if metrics["f1"] is not None else "n/a"
        acc = f"{metrics['accuracy']:.2f}" if metrics["accuracy"] is not None else "n/a"
        print(f"  {family:<22} precision={p} recall={r} f1={f1} accuracy={acc} (n={metrics['total']})")
    overall = report["overall"]
    p = f"{overall['precision']:.2f}" if overall["precision"] is not None else "n/a"
    r = f"{overall['recall']:.2f}" if overall["recall"] is not None else "n/a"
    f1 = f"{overall['f1']:.2f}" if overall["f1"] is not None else "n/a"
    acc = f"{overall['accuracy']:.2f}" if overall["accuracy"] is not None else "n/a"
    print(f"  {'OVERALL':<22} precision={p} recall={r} f1={f1} accuracy={acc} (n={overall['total']})")
    if report["missing"]:
        print(
            f"  {len(report['missing'])} ground-truth row(s) had no prediction at all "
            f"(scored as this tool's own \"not_found\" -- see journey/pets_scorer.py::score()'s fix-3 writeup):"
        )
        for entry in report["missing"][:10]:
            print(f"    - {entry['site']}: {entry['pattern']}")
        if len(report["missing"]) > 10:
            print(f"    ... and {len(report['missing']) - 10} more")
    coverage = report.get("coverage")
    if coverage:
        print(
            f"  coverage: {coverage['sites_with_output']}/{coverage['sites_attempted']} site(s) produced output; "
            f"verification_issue.blocked on {coverage['verification_issue_blocked_runs']} run(s) "
            f"across {len(coverage['verification_issue_blocked_sites'])} site(s)"
        )
        if coverage["sites_missing_output"]:
            print(f"  sites with NO output at all: {', '.join(coverage['sites_missing_output'])}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Score one (tool, model) run against a hand-labelled ground-truth CSV."
    )
    parser.add_argument("ground_truth", help="Path to the ground-truth CSV (see PLAN_PETS_COMPARISON.md 6a)")
    parser.add_argument("--tool", required=True, choices=("ours", "ours-mechanical", "theirs"))
    parser.add_argument("--model", default=None, help="Required for --tool ours/theirs; the model label/id for this run")
    parser.add_argument(
        "--judge-version", default="v1", choices=("v1", "v2"),
        help="--tool ours only: which labelled copy's own pets_comparison (v1, default) or "
             "pets_comparison_v2 (v2, PLAN_JUDGE_V2.md) output to score -- must match whichever "
             "--judge-version judge.py was run with for this --model label.",
    )
    parser.add_argument("--storage", default=None, help="Override output.root from config.yaml (--tool ours/ours-mechanical)")
    parser.add_argument("--agent-output", default=None, help="Path to the PETs artifact's own agent_output/ directory (--tool theirs)")
    parser.add_argument("--out", default=None, help="Accumulate this run into a combined JSON report at this path")
    parser.add_argument("--config", default=None, help="Path to config.yaml")
    args = parser.parse_args(argv)

    if args.tool in ("ours", "theirs") and not args.model:
        print(f"FAIL: --model is required for --tool {args.tool}")
        return 1
    if args.tool == "theirs" and not args.agent_output:
        print("FAIL: --agent-output is required for --tool theirs")
        return 1

    try:
        rows = load_ground_truth(args.ground_truth)
    except ScorerError as exc:
        print(f"FAIL: {exc}")
        return 1
    sites = ground_truth_sites(rows)

    cfg = load_config(args.config)
    storage_dir = args.storage or resolve_path(cfg.output.root)

    if args.tool == "ours":
        if args.judge_version == "v2":
            predictions = load_our_pattern_results(storage_dir, args.model, sites)
            coverage = compute_our_pattern_coverage(storage_dir, args.model, sites)
        else:
            predictions = load_our_results(storage_dir, args.model, sites)
            coverage = compute_our_coverage(storage_dir, args.model, sites)
    elif args.tool == "ours-mechanical":
        predictions = load_our_mechanical_results(storage_dir, sites)
        coverage = compute_our_mechanical_coverage(storage_dir, sites)
    else:
        predictions = load_their_results(args.agent_output, args.model, sites)
        coverage = compute_their_coverage(args.agent_output, args.model, sites)

    report = score(rows, predictions)
    report["coverage"] = coverage
    key = _report_key(args.tool, args.model, args.judge_version)
    _print_report(key, report)

    if args.out:
        combined = {}
        if os.path.isfile(args.out):
            with open(args.out, "r", encoding="utf-8") as f:
                combined = json.load(f)
        combined[key] = report
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(combined, f, indent=2)
        print(f"\nWrote {args.out} (now has {len(combined)} run(s): {sorted(combined)})")

    return 0


if __name__ == "__main__":
    sys.exit(main())
