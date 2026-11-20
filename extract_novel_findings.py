#!/usr/bin/env python3
"""CLI: extract grounded candidate novel findings from one judged
episode's `coordinator` response and append them to a shared annotation
CSV -- see PLAN_PETS_COMPARISON.md section 11.6a. Free (no LLM call):
only reads an already-ingested coordinator response.

Usage:
    python3 extract_novel_findings.py <episode_id | episode dir> --out novel_findings_candidates.csv \\
        [--site <domain>] [--model <label>] [--config path]

--site/--model default from the episode's own metadata when derivable
(site_domain; replay_source.pets_model for a replay episode) -- pass
them explicitly for a human-recorded episode judged with a label
(judge.py's own --label), which has no replay_source to default from.
"""

import argparse
import os
import sys

from config.settings import load_config, resolve_path
from journey.novel_findings import extract_candidate_novel_findings, write_novel_findings_template
from journey.schema_migration import load_episode
from recorder.interactive_v2 import EPISODE_FILENAME


def _resolve_episode_json_path(raw: str, storage_dir: str) -> str:
    if os.path.exists(raw):
        return raw if os.path.isfile(raw) else os.path.join(raw, EPISODE_FILENAME)
    return os.path.join(storage_dir, raw, EPISODE_FILENAME)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Extract grounded candidate novel findings from a judged episode.")
    parser.add_argument("episode", help="Episode id, or a path to an episode directory/episode.json")
    parser.add_argument("--out", required=True, help="Shared annotation CSV to append new candidates to")
    parser.add_argument("--site", default=None, help="Defaults to the episode's own site_domain")
    parser.add_argument("--model", default=None, help="Defaults to the episode's replay_source.pets_model, if any")
    parser.add_argument("--config", default=None, help="Path to config.yaml")
    args = parser.parse_args(argv)

    cfg = load_config(args.config)
    storage_dir = resolve_path(cfg.output.root)
    episode_json_path = _resolve_episode_json_path(args.episode, storage_dir)

    if not os.path.isfile(episode_json_path):
        print(f"FAIL: no episode file found at {episode_json_path}")
        return 1
    episode = load_episode(episode_json_path)

    meta = episode.get("episode") or {}
    site = args.site or meta.get("site_domain")
    model = args.model or (meta.get("replay_source") or {}).get("pets_model")
    if not site or not model:
        print(
            "FAIL: --site/--model could not be defaulted from this episode's metadata -- pass them explicitly "
            "(this episode has no replay_source to default --model from, or no site_domain at all)."
        )
        return 1

    findings = extract_candidate_novel_findings(episode)
    written = write_novel_findings_template(args.out, site, model, meta.get("episode_id", args.episode), findings)
    print(f"{len(findings)} grounded candidate(s) found, {written} new row(s) written to {args.out}.")
    if written < len(findings):
        print(f"({len(findings) - written} already present -- idempotent accumulation, not re-added).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
