#!/usr/bin/env python3
"""CLI: score an annotated novel-findings CSV -- see
PLAN_PETS_COMPARISON.md section 11.6a. Free (pure CSV aggregation), same
shape as pets_scorer.py.

Usage:
    python3 score_novel_findings.py novel_findings_candidates.csv [--out report.json]
"""

import argparse
import json
import sys

from journey.novel_findings import NovelFindingsError, load_novel_findings_annotations, summarize_novel_findings


def _print_report(summary: dict) -> None:
    print(f"total candidates:    {summary['total']}")
    print(f"  novel:             {summary['novel']}")
    print(f"  overlaps_existing: {summary['overlaps_existing']}")
    print(f"  noise:             {summary['noise']}")
    print(f"  unclassified:      {summary['unclassified']}")
    if summary["by_overlaps_pattern"]:
        print("\nby overlapping pattern:")
        for pattern, count in sorted(summary["by_overlaps_pattern"].items()):
            print(f"  {pattern:<32} {count}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Score an annotated novel-findings CSV.")
    parser.add_argument("annotated_csv", help="Path to the annotated novel-findings CSV")
    parser.add_argument("--out", default=None, help="Write the summary as JSON to this path too")
    args = parser.parse_args(argv)

    try:
        rows = load_novel_findings_annotations(args.annotated_csv)
    except NovelFindingsError as exc:
        print(f"FAIL: {exc}")
        return 1

    summary = summarize_novel_findings(rows)
    _print_report(summary)

    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2)
        print(f"\nWrote {args.out}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
