"""Ground-truth scorer for the PETs-comparison pilot (Layer 2) -- see
PLAN_PETS_COMPARISON.md section 6/6a for the ground-truth CSV format and
the exact metric definitions this module implements. Pure post-hoc
analysis over already-written files: no Playwright, no LLM, no file
writes except the optional combined report this module's own CLI
(pets_scorer.py) writes.

Three independent pieces:
  1. load_ground_truth() -- the hand-labelled CSV, one row per
     (site, pattern).
  2. load_our_results() / load_our_mechanical_results() -- OUR tool's
     own output (storage/<episode_id>[__<label>]/pets_comparison[_mechanical]/
     <family>.json, from journey/pets_mapping_builder.py).
  3. load_their_results() -- the PETs artifact's own
     agent_output/<site>/<family>_few_shot_role_prompting_with_CoT/
     <model>/<timestamp>/final_result.json.
All three normalize down to the same {(site, pattern_name): {"status":
"found"|"not_found", "matching_confidence": float|None}} shape, which
score() compares against ground truth -- the comparison itself has no
idea which tool/model produced a given prediction dict, by design, so
there is exactly one scoring code path for every (tool, model) run.
"""

import csv
import glob
import json
import os
from typing import Dict, List, Optional, Tuple

from journey.episode_copy import labelled_episode_id
from journey.pets_mapping_builder import PETS_FAMILIES, load_pets_attribute_mapping
from journey.schema_migration import load_episode
from recorder.interactive_v2 import EPISODE_FILENAME

GT_LABELS = ("found", "not_found")

# PETs artifact's own run_openai.py writes a 3-arg output type per family,
# e.g. "sneaking_few_shot_role_prompting_with_CoT" -- this is the ONLY
# prompt variant this pilot compares against (see PLAN_PETS_COMPARISON.md's
# own scope: "the existing coordinator role" / few_shot_role_prompting_with_CoT),
# not baseline_zero_shot or few_shot_scenarios_only, both of which also
# exist in that artifact.
_THEIRS_RUN_TYPE_SUFFIX = "_few_shot_role_prompting_with_CoT"
_THEIRS_RESULT_FILENAME = "final_result.json"


class ScorerError(ValueError):
    pass


def _all_valid_pattern_names() -> set:
    mapping = load_pets_attribute_mapping()
    names = set()
    for family in mapping["families"].values():
        names.update(family["patterns"])
    return names


def load_ground_truth(path: str) -> List[Dict]:
    """One dict per CSV row -- {site, family, pattern, label, confidence,
    evidence_notes, annotator, date} -- validated against the real
    pattern vocabulary and label vocabulary so a typo'd row fails loudly
    at load time, not silently as a missing-prediction later."""
    valid_patterns = _all_valid_pattern_names()
    rows: List[Dict] = []
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for i, row in enumerate(reader, start=2):  # row 1 is the header
            if row.get("label") not in GT_LABELS:
                raise ScorerError(
                    f"{path}:{i}: label {row.get('label')!r} must be one of {GT_LABELS} "
                    f"(site={row.get('site')!r}, pattern={row.get('pattern')!r})"
                )
            if row.get("pattern") not in valid_patterns:
                raise ScorerError(
                    f"{path}:{i}: pattern {row.get('pattern')!r} does not match any known pattern name "
                    f"-- check for a typo against config/pets_attribute_mapping.v1.yaml's own vocabulary "
                    f"(site={row.get('site')!r})"
                )
            rows.append(row)
    return rows


def ground_truth_sites(rows: List[Dict]) -> List[str]:
    return sorted({row["site"] for row in rows})


def _normalize_status(status: str) -> str:
    """"found"/"not found" (either tool's own raw vendored-schema value,
    DarkPatternMatch.status) -> "found"/"not_found" (the ground-truth
    CSV's own, CSV-friendly vocabulary -- see PLAN_PETS_COMPARISON.md 6a)."""
    return "found" if status == "found" else "not_found"


def _site_episode_dir(storage_dir: str, site_domain: str, goal: str = "ccpa_right_to_access") -> Optional[str]:
    """The BASE (unlabelled) episode directory recorded against
    `site_domain` for `goal` -- the pilot's own convention is one
    recording per site (PLAN_PETS_COMPARISON.md section 6). Directories
    containing "__" are skipped -- those are judge.py's own labelled
    copies (storage/<episode_id>__<label>/, see journey/episode_copy.py),
    which share the same site_domain/goal as their base episode; "__" is
    never a substring of an episode_id this pipeline generates on its
    own (recorder/interactive_v2.py's own id format), so this is a
    disclosed, deliberate filter, not a coincidence that happens to work
    today."""
    if not os.path.isdir(storage_dir):
        return None
    for name in sorted(os.listdir(storage_dir)):
        if "__" in name:
            continue
        episode_json_path = os.path.join(storage_dir, name, EPISODE_FILENAME)
        if not os.path.isfile(episode_json_path):
            continue
        try:
            episode = load_episode(episode_json_path)
        except Exception:
            continue
        meta = episode.get("episode") or {}
        if meta.get("site_domain") == site_domain and meta.get("goal") == goal:
            return os.path.join(storage_dir, name)
    return None


def _load_our(storage_dir: str, label: Optional[str], sites: List[str], dirname: str) -> Dict[Tuple[str, str], Dict]:
    results: Dict[Tuple[str, str], Dict] = {}
    for site in sites:
        base_dir = _site_episode_dir(storage_dir, site)
        if base_dir is None:
            continue
        episode_dir = base_dir
        if label is not None:
            episode_id = os.path.basename(base_dir)
            episode_dir = os.path.join(storage_dir, labelled_episode_id(episode_id, label))
        for family in PETS_FAMILIES:
            result_path = os.path.join(episode_dir, dirname, f"{family}.json")
            if not os.path.isfile(result_path):
                continue
            with open(result_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            for match in data.get("dark_patterns_detected") or []:
                results[(site, match["pattern_name"])] = {
                    "status": _normalize_status(match["status"]),
                    "matching_confidence": match.get("matching_confidence"),
                }
    return results


def load_our_results(storage_dir: str, label: str, sites: List[str]) -> Dict[Tuple[str, str], Dict]:
    """OUR tool's LLM pattern-judge output -- storage/<episode_id>__<label>/
    pets_comparison/<family>.json, from journey/pets_mapping_builder.py::
    ingest_pets_response(). NEVER the mechanical-OR ablation -- see
    load_our_mechanical_results() for that, kept separate deliberately:
    PLAN_PETS_COMPARISON.md item A frames the ablation as a comparison
    baseline, not a second "our tool" to score in its own right."""
    return _load_our(storage_dir, label, sites, "pets_comparison")


def load_our_mechanical_results(storage_dir: str, sites: List[str]) -> Dict[Tuple[str, str], Dict]:
    """The mechanical-OR ablation baseline -- storage/<episode_id>/
    pets_comparison_mechanical/<family>.json, computed directly from the
    BASE episode (no model, no --label copy; see build_pets_output.py)."""
    return _load_our(storage_dir, None, sites, "pets_comparison_mechanical")


def load_their_results(agent_output_dir: str, model: str, sites: List[str]) -> Dict[Tuple[str, str], Dict]:
    """The PETs artifact's own output --
    agent_output/<site>/<family>_few_shot_role_prompting_with_CoT/<model>/
    <timestamp>/final_result.json. When more than one timestamped run
    exists for a (site, family, model), the LATEST is used -- their own
    run_openai.py's `stamp = datetime.now().strftime("%Y%m%d-%H%M%S")`
    sorts correctly as a plain string, so the lexicographically-last glob
    match is always the most recent run, no datetime parsing needed."""
    results: Dict[Tuple[str, str], Dict] = {}
    for site in sites:
        for family in PETS_FAMILIES:
            pattern = os.path.join(
                agent_output_dir, site, f"{family}{_THEIRS_RUN_TYPE_SUFFIX}", model, "*", _THEIRS_RESULT_FILENAME
            )
            matches = sorted(glob.glob(pattern))
            if not matches:
                continue
            with open(matches[-1], "r", encoding="utf-8") as f:
                data = json.load(f)
            for match in data.get("dark_patterns_detected") or []:
                results[(site, match["pattern_name"])] = {
                    "status": _normalize_status(match["status"]),
                    "matching_confidence": match.get("matching_confidence"),
                }
    return results


def _confusion_metrics(counts: Dict[str, int]) -> Dict:
    tp, fp, fn, tn = counts["tp"], counts["fp"], counts["fn"], counts["tn"]
    total = tp + fp + fn + tn
    precision = (tp / (tp + fp)) if (tp + fp) else None
    recall = (tp / (tp + fn)) if (tp + fn) else None
    if precision is None or recall is None:
        f1 = None
    elif precision + recall == 0:
        f1 = 0.0
    else:
        f1 = 2 * precision * recall / (precision + recall)
    accuracy = ((tp + tn) / total) if total else None
    return {
        **counts,
        "total": total,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "accuracy": accuracy,
    }


def score(ground_truth_rows: List[Dict], predictions: Dict[Tuple[str, str], Dict]) -> Dict:
    """Per PLAN_PETS_COMPARISON.md section 6a's exact metric definitions:
    TP = ground truth found AND predicted found; FP = ground truth
    not_found AND predicted found; FN = ground truth found AND predicted
    not_found; TN = both not_found. Computed per pattern, then aggregated
    per family and overall.

    A ground-truth row with NO matching prediction (the tool never
    produced an entry for that site/pattern -- e.g. a crashed run, or a
    family never built/ingested) is excluded from every count entirely
    and reported separately under "missing" -- never silently treated as
    "not_found", which would be inventing a result the tool never
    actually produced."""
    by_pattern: Dict[str, Dict[str, int]] = {}
    missing: List[Dict] = []

    for row in ground_truth_rows:
        pattern = row["pattern"]
        prediction = predictions.get((row["site"], pattern))
        bucket = by_pattern.setdefault(pattern, {"tp": 0, "fp": 0, "fn": 0, "tn": 0})
        if prediction is None:
            missing.append({"site": row["site"], "pattern": pattern})
            continue

        gt_found = row["label"] == "found"
        pred_found = prediction["status"] == "found"
        if gt_found and pred_found:
            bucket["tp"] += 1
        elif not gt_found and pred_found:
            bucket["fp"] += 1
        elif gt_found and not pred_found:
            bucket["fn"] += 1
        else:
            bucket["tn"] += 1

    per_pattern = {pattern: _confusion_metrics(counts) for pattern, counts in by_pattern.items()}

    mapping = load_pets_attribute_mapping()
    pattern_to_family = {
        pattern_name: family_name
        for family_name, family in mapping["families"].items()
        for pattern_name in family["patterns"]
    }

    per_family: Dict[str, Dict] = {}
    for family_name in PETS_FAMILIES:
        family_counts = {"tp": 0, "fp": 0, "fn": 0, "tn": 0}
        for pattern, counts in by_pattern.items():
            if pattern_to_family.get(pattern) == family_name:
                for key in family_counts:
                    family_counts[key] += counts[key]
        per_family[family_name] = _confusion_metrics(family_counts)

    overall_counts = {"tp": 0, "fp": 0, "fn": 0, "tn": 0}
    for counts in by_pattern.values():
        for key in overall_counts:
            overall_counts[key] += counts[key]

    return {
        "per_pattern": per_pattern,
        "per_family": per_family,
        "overall": _confusion_metrics(overall_counts),
        "missing": missing,
    }
