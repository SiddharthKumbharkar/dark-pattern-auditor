#!/usr/bin/env python3
"""CLI: replay the PETs-comparison artifact's own recorded trajectory for
one (domain, model) -- see PLAN_PETS_COMPARISON.md section 11.

Usage:
    python3 replay_pets.py <domain> --pets-run-root <path>/agent_output \\
        --model <gpt-5-2025-08-07|gpt-5.6-luna> [--goal ccpa_right_to_access] \\
        [--operator <name>] [--sector <label>] [--settle-seconds 10] \\
        [--headed] [--dry-run] [--config path]

--dry-run builds and prints the per-pass + merged URL lists (free, no
browser, no storage write) -- the way to verify what will be replayed
before spending any browse time. Without --dry-run, this also launches
headless Chromium (--headed for a visible window) and writes a new
episode under output.root, same return contract as `record.py record`.
"""

import argparse
import getpass
import os
import sys
from datetime import datetime, timezone

from config.settings import load_config, resolve_path
from journey.pets_trajectory import build_merged_trajectory
from recorder.replay import DEFAULT_SETTLE_SECONDS, replay_pets_trajectory


def _default_operator() -> str:
    return os.environ.get("DARK_PATTERN_OPERATOR") or getpass.getuser()


def _new_episode_id() -> str:
    return f"episode_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%f')}Z"


def _print_trajectory(domain: str, model: str, trajectory: dict) -> None:
    print(f"Resolved runs for {domain!r} / {model!r}:")
    for family, pass_data in trajectory["per_pass"].items():
        run_dir = pass_data["run_dir"]
        if run_dir is None:
            print(f"  {family:<24} -> (no run found)")
            continue
        print(f"  {family:<24} -> {run_dir}  ({len(pass_data['raw_urls'])} raw URL(s))")

    print("\nMerged, de-duplicated, in order:")
    if not trajectory["merged"]:
        print("  (none)")
    for i, entry in enumerate(trajectory["merged"], start=1):
        label = entry["source_label"] or "(none)"
        print(f"  {i:>2}  {entry['url']:<60}  source={entry['source_family']:<24}  label={label}")

    if trajectory["warnings"]:
        print(f"\n{len(trajectory['warnings'])} warning(s):")
        for warning in trajectory["warnings"]:
            print(f"  - {warning}")

    print(f"\n{len(trajectory['merged'])} distinct URL(s).")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Replay the PETs-comparison artifact's own recorded trajectory.")
    parser.add_argument("domain", help="Bare domain, matching agent_output/<domain>/ exactly")
    parser.add_argument("--pets-run-root", required=True, help="Path to the PETs artifact's own agent_output/ directory")
    parser.add_argument("--model", required=True, help="Which model's runs to replay, e.g. gpt-5-2025-08-07")
    parser.add_argument("--goal", default="ccpa_right_to_access", help="Goal id from the goal library (see list-goals)")
    parser.add_argument("--operator", default=None)
    parser.add_argument("--sector", default="unknown")
    parser.add_argument("--settle-seconds", type=float, default=DEFAULT_SETTLE_SECONDS)
    parser.add_argument("--headed", action="store_true", help="Launch a visible browser window (default: headless)")
    parser.add_argument("--dry-run", action="store_true", help="Only print the per-pass/merged URL lists -- no browser, no write")
    parser.add_argument("--config", default=None, help="Path to config.yaml")
    args = parser.parse_args(argv)

    trajectory = build_merged_trajectory(args.pets_run_root, args.domain, args.model)
    _print_trajectory(args.domain, args.model, trajectory)

    if args.dry_run:
        return 0

    if not trajectory["merged"]:
        print(f"\nFAIL: no URLs resolved for domain={args.domain!r} model={args.model!r} -- nothing to replay.")
        return 1

    cfg = load_config(args.config)
    goal = next((g for g in cfg.goals if g.id == args.goal), None)
    if goal is None:
        valid_ids = ", ".join(g.id for g in cfg.goals)
        print(f"FAIL: unknown --goal {args.goal!r}. Valid goal ids: {valid_ids}", file=sys.stderr)
        return 1

    storage_dir = resolve_path(cfg.output.root)
    episode_id = _new_episode_id()
    operator = args.operator or _default_operator()

    print(f"\nEpisode: {episode_id}  ->  {os.path.join(storage_dir, episode_id)}")
    print(f"Replaying {len(trajectory['merged'])} URL(s) (viewport 1920x1080, locale en-US, settle {args.settle_seconds}s)...")

    episode_doc = replay_pets_trajectory(
        storage_dir=storage_dir,
        episode_id=episode_id,
        site_domain=args.domain,
        sector=args.sector,
        goal_id=goal.id,
        goal_description=goal.description,
        operator=operator,
        config=cfg,
        merged_trajectory=trajectory,
        pets_run_root=args.pets_run_root,
        pets_model=args.model,
        headless=not args.headed,
        settle_seconds=args.settle_seconds,
    )

    excluded = sum(1 for s in episode_doc["steps"] if s["capture_excluded"])
    failed = sum(1 for s in episode_doc["steps"] if s["capture_error"])
    mismatched = sum(1 for s in episode_doc["steps"] if s["capture_error"] and "redirect_mismatch" in s["capture_error"])
    replay_mismatched = sum(1 for s in episode_doc["steps"] if s.get("replay_mismatch"))
    print(
        f"Done. {len(episode_doc['steps'])}/{len(trajectory['merged'])} captured, "
        f"{excluded} excluded, {failed} with a capture error ({mismatched} redirect mismatch(es))."
    )
    if replay_mismatched:
        print(f"  {replay_mismatched} step(s) flagged replay_mismatch -- see each step's own replay_mismatch_reason:")
        for s in episode_doc["steps"]:
            if s.get("replay_mismatch"):
                print(f"    step {s['step_id']}: {s['page_url_redacted']}")
    print(f"episode_id: {episode_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
