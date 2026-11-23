#!/usr/bin/env python3
"""CLI: compare our tool and the PETs-comparison artifact on the SAME
site -- see PLAN_PETS_COMPARISON.md section 11, section 6/6a. A thin
orchestration layer over journey/pets_trajectory.py and
journey/pets_scorer.py, no new scoring logic of its own.

Usage:
    python3 compare_site.py <domain> --pets-run-root <path>/agent_output \\
        --model <gpt-5-2025-08-07|gpt-5.6-luna> --label <gpt5|luna> \\
        [--ground-truth path] [--storage path] [--config path]

--model is the real PETs model id (matches agent_output/'s own folder
name AND replay_pets.py's own --model, stored in
episode.replay_source.pets_model). --label is judge.py's own short
label for OUR episode copy (storage/<id>__<label>/) -- these are
deliberately two different flags because the existing pilot convention
(see PLAN_PETS_COMPARISON.md's runbook) already uses two different
strings for the same model (`judge <id> --model gpt-5-2025-08-07 --label
gpt5`); compare_site.py does not invent a new convention, it just needs
both of the existing ones.

Known limitation (narrowed): "ours" URLs come from a step's
page_url_redacted, which has been through recorder/redaction.py::
redact_url() (a 20+-char opaque-LOOKING path segment or fragment -- a
session id, upload token, etc. -- is replaced with "[TOKEN]"; a real,
readable hyphenated slug like "data-request-instructions" is no longer
caught by this, see redact_url's own docstring); "theirs" URLs
(journey/pets_trajectory.py) are read verbatim from urls.txt, never
redacted. A real site whose URL legitimately contains a genuinely
opaque-looking segment (e.g. tunnldata.com's base64 request id) can
still show a spurious mismatch here for a masking reason, not a real
"didn't see the same page" difference -- just a much narrower set of
URLs than before. Not worked around further -- redacting "theirs" too
would blur the distinction between what the PETs artifact actually saw
(raw) and what we recorded (through our own masking pipeline).

The URL diff below also now preserves each URL's own fragment (see
journey/pets_trajectory.py::normalize_url()'s own docstring) -- a
hash-routed SPA page our tool and theirs visited with DIFFERENT
fragments will correctly show up as two distinct URLs here, not one
"both saw this page" false match (the exact class of bug that hid
zs.com's own BigID consumer-request mismatch from this report before).
"""

import argparse
import os
import sys
from typing import Dict, List, Optional

from config.settings import load_config, resolve_path
from journey.novel_findings import extract_candidate_novel_findings, load_novel_findings_annotations, summarize_novel_findings
from journey.pets_scorer import (
    _normalize_pattern_key,
    load_ground_truth,
    load_our_results,
    load_their_results,
    replay_episode_dir,
    score,
)
from journey.pets_trajectory import build_merged_trajectory, normalize_url
from journey.schema_migration import load_episode
from recorder.interactive_v2 import EPISODE_FILENAME


def _ours_url_list(episode: Dict) -> List[Dict]:
    return [
        {
            "url": step.get("page_url_redacted"),
            "step_id": step.get("step_id"),
            "capture_excluded": step.get("capture_excluded", False),
        }
        for step in episode.get("steps") or []
    ]


def _print_url_diff(theirs_urls: List[str], ours: List[Dict]) -> None:
    ours_normalized = {normalize_url(o["url"]) for o in ours if o["url"]}
    theirs_normalized = {normalize_url(u) for u in theirs_urls}

    print(f"Theirs (merged from 3 passes): {len(theirs_urls)} URL(s)")
    print(f"Ours   (replay episode):       {len(ours)} URL(s)")
    print()
    print(f"  {'URL':<60}  {'theirs':<8}{'ours':<8}")
    all_urls = sorted(theirs_normalized | ours_normalized)
    for url in all_urls:
        in_theirs = "yes" if url in theirs_normalized else "no"
        in_ours = "yes" if url in ours_normalized else "no"
        print(f"  {url:<60}  {in_theirs:<8}{in_ours:<8}")

    matched = len(theirs_normalized & ours_normalized)
    print(f"\nMatch: {matched}/{len(theirs_normalized)}.")
    only_theirs = theirs_normalized - ours_normalized
    only_ours = ours_normalized - theirs_normalized
    if only_theirs:
        print(f"Seen by theirs, not ours ({len(only_theirs)}): {', '.join(sorted(only_theirs))}")
    if only_ours:
        print(f"Seen by ours, not theirs ({len(only_ours)}): {', '.join(sorted(only_ours))}")
    if not only_theirs and not only_ours:
        print("No pages seen by one tool and not the other.")


def _status_for(predictions: Dict, domain: str, pattern: str) -> Optional[str]:
    """Same case/whitespace-tolerant join score() itself uses internally
    (_normalize_pattern_key) -- returns None (not "not_found") when the
    tool produced no entry at all for this (domain, pattern), so the
    table below can show "(no output)" distinctly from a real "not_found"."""
    target = _normalize_pattern_key(pattern)
    for (site, raw_pattern), prediction in predictions.items():
        if site == domain and _normalize_pattern_key(raw_pattern) == target:
            return prediction["status"]
    return None


def _print_pattern_table(domain: str, domain_rows: List[Dict], ours: Dict, theirs: Dict) -> None:
    print(f"\n{'pattern':<32}{'theirs':<16}{'ours':<16}{'ground truth':<16}")
    for row in domain_rows:
        pattern = row["pattern"]
        theirs_status = _status_for(theirs, domain, pattern) or "(no output)"
        ours_status = _status_for(ours, domain, pattern) or "(no output)"
        print(f"{pattern:<32}{theirs_status:<16}{ours_status:<16}{row['label']:<16}")


def _print_replay_mismatches(episode: Dict) -> None:
    """Steps recorder/replay.py flagged as replay_mismatch (our replay
    rendered an error/empty page at a URL where the PETs agent's own
    extracted content looked substantive) -- see
    journey/pets_trajectory.py::pets_agent_saw_substantive_content()'s
    own docstring on why this is a best-effort flag for human review,
    not a guarantee."""
    flagged = [s for s in episode.get("steps") or [] if s.get("replay_mismatch")]
    if not flagged:
        return
    print(f"\n{len(flagged)} step(s) flagged replay_mismatch (see each step's own replay_mismatch_reason):")
    for step in flagged:
        print(f"  step {step['step_id']}: {step['page_url_redacted']}")
        print(f"    {step.get('replay_mismatch_reason')}")


def _print_novel_findings_section(episode: Dict, domain: str, model: str, novel_findings_report: Optional[str]) -> None:
    """Section 11.6a's third compare-site section. Without
    --novel-findings-report, prints the grounded candidate list as-is
    (clearly labeled "not yet classified") -- these are candidates, not
    confirmed findings, same disclosure every number in this plan
    carries. With it, prints the classification counts from an already-
    annotated CSV, filtered to this (domain, model)."""
    candidates = extract_candidate_novel_findings(episode)
    print("\nCandidate novel findings (ours only -- outside the PoPETs taxonomy, grounded evidence only):")
    if not candidates:
        print("  (none)")
    else:
        for finding in candidates:
            print(f"  [{finding['ui_region']}] {finding['pattern_name']!r} ({', '.join(finding['attributes'])})")
    print(
        f"{len(candidates)} candidate finding(s) extracted. Not yet classified -- run "
        f"`extract-novel-findings <episode_id> --out <csv>` then annotate before citing these as confirmed findings."
    )

    if novel_findings_report:
        try:
            rows = load_novel_findings_annotations(novel_findings_report)
        except Exception as exc:
            print(f"\nFAIL: could not load --novel-findings-report: {exc}", file=sys.stderr)
            return
        domain_rows = [r for r in rows if r.get("site") == domain and r.get("model") == model]
        summary = summarize_novel_findings(domain_rows)
        print(
            f"\nAnnotated: {summary['total']} candidate(s) for this (domain, model) -- "
            f"novel={summary['novel']}, overlaps_existing={summary['overlaps_existing']}, "
            f"noise={summary['noise']}, unclassified={summary['unclassified']}"
        )


def _print_rollup(label: str, report: Dict) -> None:
    overall = report["overall"]
    p = f"{overall['precision']:.2f}" if overall["precision"] is not None else "n/a"
    r = f"{overall['recall']:.2f}" if overall["recall"] is not None else "n/a"
    f1 = f"{overall['f1']:.2f}" if overall["f1"] is not None else "n/a"
    acc = f"{overall['accuracy']:.2f}" if overall["accuracy"] is not None else "n/a"
    print(f"  {label:<14} precision={p} recall={r} f1={f1} accuracy={acc} (n={overall['total']})")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Compare our tool and the PETs artifact on the same site.")
    parser.add_argument("domain", help="Bare domain, matching agent_output/<domain>/ exactly")
    parser.add_argument("--pets-run-root", required=True, help="Path to the PETs artifact's own agent_output/ directory")
    parser.add_argument("--model", required=True, help="The real PETs model id, e.g. gpt-5-2025-08-07")
    parser.add_argument("--label", required=True, help="judge.py's own short label for our episode copy, e.g. gpt5")
    parser.add_argument("--ground-truth", default=None, help="Path to the ground-truth CSV -- adds the per-pattern table")
    parser.add_argument("--novel-findings-report", default=None, help="Path to an already-annotated novel-findings CSV -- adds classification counts")
    parser.add_argument("--storage", default=None, help="Override output.root from config.yaml")
    parser.add_argument("--config", default=None, help="Path to config.yaml")
    args = parser.parse_args(argv)

    cfg = load_config(args.config)
    storage_dir = args.storage or resolve_path(cfg.output.root)

    trajectory = build_merged_trajectory(args.pets_run_root, args.domain, args.model)
    theirs_urls = [entry["url"] for entry in trajectory["merged"]]

    episode_dir = replay_episode_dir(storage_dir, args.domain, args.model, label=args.label)
    if episode_dir is None:
        print(
            f"FAIL: no replay episode found for domain={args.domain!r} model={args.model!r} under {storage_dir} "
            f"-- run `replay-pets {args.domain} --pets-run-root ... --model {args.model}` first.",
            file=sys.stderr,
        )
        return 1
    episode = load_episode(os.path.join(episode_dir, EPISODE_FILENAME))
    ours = _ours_url_list(episode)

    _print_url_diff(theirs_urls, ours)
    _print_replay_mismatches(episode)

    if args.ground_truth:
        try:
            rows = load_ground_truth(args.ground_truth)
        except Exception as exc:  # ScorerError or a real file error
            print(f"\nFAIL: could not load --ground-truth: {exc}", file=sys.stderr)
            return 1
        domain_rows = [r for r in rows if r["site"] == args.domain]
        if not domain_rows:
            print(f"\n(no ground-truth rows for site={args.domain!r} -- skipping the pattern table)")
        else:
            ours_predictions = load_our_results(storage_dir, args.label, [args.domain])
            theirs_predictions = load_their_results(args.pets_run_root, args.model, [args.domain])
            _print_pattern_table(args.domain, domain_rows, ours_predictions, theirs_predictions)
            print()
            _print_rollup(f"ours ({args.label})", score(domain_rows, ours_predictions))
            _print_rollup(f"theirs ({args.model})", score(domain_rows, theirs_predictions))

    _print_novel_findings_section(episode, args.domain, args.model, args.novel_findings_report)

    return 0


if __name__ == "__main__":
    sys.exit(main())
