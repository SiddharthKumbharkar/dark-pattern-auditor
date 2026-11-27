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
All three normalize down to the same {(site, pattern_name):
{"status": "found"|"not_found", "matching_confidence": float|None}}
shape (pattern_name exactly as the source JSON spelled it -- NOT
pre-normalized), which score() compares against ground truth. score()
itself builds a case/whitespace-tolerant lookup over whatever
predictions dict it's given (via _normalize_pattern_key() -- fix 3), so
a model's own formatting drift on a pattern name never silently produces
a spurious "missing" row, regardless of which loader (or a hand-built
dict, in a test) produced the dict -- the comparison itself has no idea
which tool/model produced a given prediction dict, by design, so there
is exactly one scoring code path for every (tool, model) run.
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

# Fix 4 (PLAN_PETS_COMPARISON.md's runbook): these three domains appear in
# the PETs-comparison artifact's own few-shot prompt examples (see
# prompts/few_shot_role_prompting_with_CoT/*.json in that artifact's repo)
# -- scoring a pilot site that the artifact's own prompt already shows it
# a worked example for would bias the comparison in its favor (it isn't
# being asked to generalize, it's recognizing a rehearsed case). Never a
# valid pilot site, in the ground-truth CSV or anywhere else this pilot
# records against.
FEW_SHOT_EXAMPLE_SITES = frozenset({"wealthfeed.com", "thedatagroup.com", "truthfinder.com"})

# PETs artifact's own run_openai.py writes a 3-arg output type per family,
# e.g. "sneaking_few_shot_role_prompting_with_CoT" -- this is the ONLY
# prompt variant this pilot compares against (see PLAN_PETS_COMPARISON.md's
# own scope: "the existing coordinator role" / few_shot_role_prompting_with_CoT),
# not baseline_zero_shot or few_shot_scenarios_only, both of which also
# exist in that artifact.
THEIRS_RUN_TYPE_SUFFIX = "_few_shot_role_prompting_with_CoT"
THEIRS_RESULT_FILENAME = "final_result.json"


def latest_timestamped_run_dir(model_dir: str) -> Optional[str]:
    """model_dir/<timestamp>/ -- the latest-timestamp-wins glob shared by
    _iter_their_result_files() below and journey/pets_trajectory.py's own
    run resolution (PLAN_PETS_COMPARISON.md section 11). Their own
    run_openai.py's `stamp = datetime.now().strftime("%Y%m%d-%H%M%S")`
    sorts correctly as a plain string, so the lexicographically-last
    directory is always the most recent run -- no datetime parsing
    needed. None if model_dir doesn't exist or has no timestamp
    subdirectories at all."""
    candidates = sorted(p for p in glob.glob(os.path.join(model_dir, "*")) if os.path.isdir(p))
    return candidates[-1] if candidates else None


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
    at load time, not silently as a missing-prediction later. Pattern
    matching against the vocabulary is case/whitespace-tolerant (fix 3,
    via _normalize_pattern_key()) -- an annotator's "conflicting
    information" is accepted, but row["pattern"] itself is left exactly
    as typed (never silently rewritten to the canonical spelling), since
    it's also the string shown in reports."""
    valid_patterns_by_key = {_normalize_pattern_key(p): p for p in _all_valid_pattern_names()}
    rows: List[Dict] = []
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for i, row in enumerate(reader, start=2):  # row 1 is the header
            if row.get("label") not in GT_LABELS:
                raise ScorerError(
                    f"{path}:{i}: label {row.get('label')!r} must be one of {GT_LABELS} "
                    f"(site={row.get('site')!r}, pattern={row.get('pattern')!r})"
                )
            if _normalize_pattern_key(row.get("pattern")) not in valid_patterns_by_key:
                raise ScorerError(
                    f"{path}:{i}: pattern {row.get('pattern')!r} does not match any known pattern name "
                    f"-- check for a typo against config/pets_attribute_mapping.v1.yaml's own vocabulary "
                    f"(site={row.get('site')!r})"
                )
            if (row.get("site") or "").strip().lower() in FEW_SHOT_EXAMPLE_SITES:
                raise ScorerError(
                    f"{path}:{i}: site {row.get('site')!r} appears in the PETs-comparison artifact's own "
                    f"few-shot prompt examples -- it must never be used as a pilot site (see "
                    f"FEW_SHOT_EXAMPLE_SITES/PLAN_PETS_COMPARISON.md's fix-4 runbook entry); remove this row "
                    f"and record a different site instead"
                )
            rows.append(row)
    return rows


def ground_truth_sites(rows: List[Dict]) -> List[str]:
    return sorted({row["site"] for row in rows})


def _normalize_status(status: Optional[str]) -> str:
    """"found"/"not found" (either tool's own raw vendored-schema value,
    DarkPatternMatch.status) -> "found"/"not_found" (the ground-truth
    CSV's own, CSV-friendly vocabulary -- see PLAN_PETS_COMPARISON.md 6a).
    Case/whitespace-tolerant (fix 3): a model occasionally emits "Found"
    or "not found " -- treated identically to "found"/"not found"."""
    return "found" if (status or "").strip().casefold() == "found" else "not_found"


def _normalize_pattern_key(pattern_name: str) -> str:
    """Case/whitespace-tolerant join key for a pattern name (fix 3) --
    collapses internal whitespace runs to one space and casefolds, so
    "Conflicting  Information" or "conflicting information" (an LLM's or
    a JSON round-trip's own formatting drift) still joins against the
    ground-truth CSV's own canonical "Conflicting Information". Used only
    as a dict KEY; the ground-truth row's own (canonical) spelling is
    always what gets displayed/reported."""
    return " ".join((pattern_name or "").split()).casefold()


def _site_episode_dir(
    storage_dir: str, site_domain: str, goal: str = "ccpa_right_to_access", label: Optional[str] = None
) -> Optional[str]:
    """The BASE (unlabelled) episode directory recorded against
    `site_domain` for `goal`. Directories containing "__" are skipped --
    those are judge.py's own labelled copies (storage/<episode_id>__<label>/,
    see journey/episode_copy.py), which share the same site_domain/goal as
    their base episode; "__" is never a substring of an episode_id this
    pipeline generates on its own (recorder/interactive_v2.py's own id
    format), so this is a disclosed, deliberate filter, not a coincidence
    that happens to work today.

    `label`: disambiguates when MORE THAN ONE base episode matches
    (site_domain, goal) -- a real case replay_pets.py introduced
    (PLAN_PETS_COMPARISON.md section 11): a human-recorded site was
    always singular (the pilot's original one-recording-per-site
    convention), but replaying the same site against two different
    models now legitimately produces two base episodes for the same
    site. Among all matching candidates, prefers the one whose own
    "__<label>" labelled copy actually exists on disk; falls back to
    the first match (by name) when no candidate has one, or when label
    is None -- unchanged from this function's original, unambiguous-case
    behavior."""
    if not os.path.isdir(storage_dir):
        return None
    candidates = []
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
            candidates.append(name)

    if not candidates:
        return None
    if label is not None:
        for name in candidates:
            if os.path.isdir(os.path.join(storage_dir, labelled_episode_id(name, label))):
                return os.path.join(storage_dir, name)
    return os.path.join(storage_dir, candidates[0])


def replay_episode_dir(
    storage_dir: str, site_domain: str, model: str, goal: str = "ccpa_right_to_access", label: Optional[str] = None
) -> Optional[str]:
    """The BASE episode directory produced by `replay_pets.py` for
    (site_domain, model) -- compare_site.py's own "ours" URL/pattern
    source (PLAN_PETS_COMPARISON.md section 11). Unlike
    _site_episode_dir() above (one recording per site, the human-driven
    pilot's convention), more than one replay episode can legitimately
    exist per site -- one per model -- so this also filters on
    episode.replay_source.pets_model, not just site_domain/goal. Skips
    judge.py's own "__<label>" copies, same reason as _site_episode_dir.

    `label`: same disambiguation `_site_episode_dir` already has, for
    the same reason -- re-running `replay-pets` more than once for the
    same (site_domain, model) (e.g. while debugging a capture bug, as
    happened for vrtcal.com) legitimately leaves more than one matching
    base episode on disk; without this, the first one by name (often
    the oldest, buggiest attempt) silently wins. Prefers the candidate
    whose own "__<label>" copy actually exists on disk; falls back to
    the first match when no candidate has one, or when label is None --
    unchanged behavior for the already-unambiguous case."""
    if not os.path.isdir(storage_dir):
        return None
    candidates = []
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
        replay_source = meta.get("replay_source") or {}
        if (
            meta.get("site_domain") == site_domain
            and meta.get("goal") == goal
            and meta.get("collection_mode") == "replay"
            and replay_source.get("pets_model") == model
        ):
            candidates.append(name)

    if not candidates:
        return None
    if label is not None:
        for name in candidates:
            if os.path.isdir(os.path.join(storage_dir, labelled_episode_id(name, label))):
                return os.path.join(storage_dir, name)
    return os.path.join(storage_dir, candidates[0])


def _iter_our_result_files(
    storage_dir: str, label: Optional[str], sites: List[str], dirname: str, filenames: Optional[List[str]] = None,
):
    """Yields (site, filename, data_or_None) for every (site, filename)
    pair -- data is None whenever no result file exists for that pair
    (no base episode recorded, or that file was never built/ingested),
    so callers (the predictions loader below, and compute_our_coverage()/
    compute_our_mechanical_coverage() -- fix 3's coverage/completion
    table) can tell "no output" apart from "output with zero patterns
    found" without each re-implementing this same path resolution.

    `filenames` defaults to PETS_FAMILIES (judge_v1's pets_comparison/
    <family>.json shape) -- judge_v2 passes pattern slugs instead
    (pets_comparison_v2/<pattern_slug>.json, same DarkPatternRunResult
    shape per file, see journey/pets_mapping_builder.py::
    ingest_pets_pattern_response()'s own docstring)."""
    if filenames is None:
        filenames = list(PETS_FAMILIES)
    for site in sites:
        base_dir = _site_episode_dir(storage_dir, site, label=label)
        if base_dir is None:
            for filename in filenames:
                yield site, filename, None
            continue
        episode_dir = base_dir
        if label is not None:
            episode_id = os.path.basename(base_dir)
            episode_dir = os.path.join(storage_dir, labelled_episode_id(episode_id, label))
        for filename in filenames:
            result_path = os.path.join(episode_dir, dirname, f"{filename}.json")
            if not os.path.isfile(result_path):
                yield site, filename, None
                continue
            with open(result_path, "r", encoding="utf-8") as f:
                yield site, filename, json.load(f)


def _load_our(
    storage_dir: str, label: Optional[str], sites: List[str], dirname: str, filenames: Optional[List[str]] = None,
) -> Dict[Tuple[str, str], Dict]:
    results: Dict[Tuple[str, str], Dict] = {}
    for site, _filename, data in _iter_our_result_files(storage_dir, label, sites, dirname, filenames):
        if data is None:
            continue
        for match in data.get("dark_patterns_detected") or []:
            results[(site, match["pattern_name"])] = {
                "status": _normalize_status(match["status"]),
                "matching_confidence": match.get("matching_confidence"),
            }
    return results


def _coverage_from_result_files(iterator, sites: List[str]) -> Dict:
    """Shared tally for compute_our_coverage()/compute_our_mechanical_coverage()/
    compute_their_coverage() below (fix 3's coverage/completion table) --
    each passes its own (site, family, data_or_None) iterator over the
    SAME shape _iter_our_result_files()/_iter_their_result_files() yield,
    so the tallying logic (which sites produced ANY output at all, and
    how many of their runs self-reported verification_issue.blocked)
    is written exactly once."""
    sites_with_output: set = set()
    blocked_sites: set = set()
    blocked_runs = 0
    for site, _filename, data in iterator:
        if data is None:
            continue
        sites_with_output.add(site)
        issue = data.get("verification_issue") or {}
        if issue.get("blocked"):
            blocked_runs += 1
            blocked_sites.add(site)
    return {
        "sites_attempted": len(sites),
        "sites_with_output": len(sites_with_output),
        "sites_missing_output": sorted(set(sites) - sites_with_output),
        "verification_issue_blocked_runs": blocked_runs,
        "verification_issue_blocked_sites": sorted(blocked_sites),
    }


def compute_our_coverage(storage_dir: str, label: str, sites: List[str]) -> Dict:
    """Coverage/completion table for OUR tool's LLM pattern-judge output
    (see load_our_results() for the matching predictions loader) --
    {sites_attempted, sites_with_output, sites_missing_output,
    verification_issue_blocked_runs, verification_issue_blocked_sites}.
    "sites_with_output" counts a site once as soon as ANY family's file
    exists for it, not all 3 -- a partial run still produced something to
    score. "_runs" counts every (site, family) pair whose own
    verification_issue.blocked is true (up to 3 per site); "_sites" is
    the distinct site count, for when only "how many sites were blocked
    at all" matters."""
    return _coverage_from_result_files(_iter_our_result_files(storage_dir, label, sites, "pets_comparison"), sites)


def compute_our_pattern_coverage(storage_dir: str, label: str, sites: List[str]) -> Dict:
    """judge_v2's analog of compute_our_coverage() -- same shape, reading
    pets_comparison_v2/<pattern_slug>.json (8 files/episode) instead of
    pets_comparison/<family>.json (3 files/episode)."""
    from journey.pets_mapping_builder import ALL_PATTERNS_V2, PETS_COMPARISON_V2_DIRNAME, pattern_slug

    filenames = [pattern_slug(p) for p in ALL_PATTERNS_V2]
    return _coverage_from_result_files(
        _iter_our_result_files(storage_dir, label, sites, PETS_COMPARISON_V2_DIRNAME, filenames), sites
    )


def compute_our_mechanical_coverage(storage_dir: str, sites: List[str], label: Optional[str] = None) -> Dict:
    """Same as compute_our_coverage() but for the mechanical-OR ablation
    (see load_our_mechanical_results() for why `label` is needed in
    practice despite the ablation being conceptually model-independent)."""
    return _coverage_from_result_files(
        _iter_our_result_files(storage_dir, label, sites, "pets_comparison_mechanical"), sites
    )


def load_our_results(storage_dir: str, label: str, sites: List[str]) -> Dict[Tuple[str, str], Dict]:
    """OUR tool's LLM pattern-judge output -- storage/<episode_id>__<label>/
    pets_comparison/<family>.json, from journey/pets_mapping_builder.py::
    ingest_pets_response(). NEVER the mechanical-OR ablation -- see
    load_our_mechanical_results() for that, kept separate deliberately:
    PLAN_PETS_COMPARISON.md item A frames the ablation as a comparison
    baseline, not a second "our tool" to score in its own right."""
    return _load_our(storage_dir, label, sites, "pets_comparison")


def load_our_pattern_results(storage_dir: str, label: str, sites: List[str]) -> Dict[Tuple[str, str], Dict]:
    """judge_v2's analog of load_our_results() -- storage/<episode_id>
    __<label>/pets_comparison_v2/<pattern_slug>.json, from
    journey/pets_mapping_builder.py::ingest_pets_pattern_response()
    (PLAN_JUDGE_V2.md items 1/3/4A). Same (site, pattern_name) -> {status,
    matching_confidence} shape as load_our_results(), so score() works
    unchanged against either version's output -- see judge.py's own
    --judge-version flag for how a labelled copy ends up with one shape
    or the other."""
    from journey.pets_mapping_builder import ALL_PATTERNS_V2, PETS_COMPARISON_V2_DIRNAME, pattern_slug

    filenames = [pattern_slug(p) for p in ALL_PATTERNS_V2]
    return _load_our(storage_dir, label, sites, PETS_COMPARISON_V2_DIRNAME, filenames)


def load_our_mechanical_results(storage_dir: str, sites: List[str], label: Optional[str] = None) -> Dict[Tuple[str, str], Dict]:
    """The mechanical-OR ablation baseline. Conceptually model-independent
    (it's computed straight from the base episode's own signals/attribute
    code-agent results, no LLM call) -- `build_pets_output.py` does write
    it to storage/<episode_id>/pets_comparison_mechanical/<family>.json
    with no label, exactly as this function's `label=None` default reads.

    In practice, though, `judge.py` (the path actually used in this
    project's runbook) computes and writes the SAME mechanical-OR output
    into the LABELLED copy's own directory --
    storage/<episode_id>__<label>/pets_comparison_mechanical/<family>.json
    -- as a side effect of a real `judge` run (see judge.py's own
    `_write_mechanical_pets_outputs`/`target` var, called on the labelled
    copy, not the base episode). Calling this with `label=None` after a
    `judge` run silently finds nothing (a real bug: looked like "the
    ablation found zero patterns everywhere," which is not what happened
    -- the file was just never at the path being read). Pass the same
    `label` used for the `judge` run to find it."""
    return _load_our(storage_dir, label, sites, "pets_comparison_mechanical")


def _iter_their_result_files(agent_output_dir: str, model: str, sites: List[str]):
    """Yields (site, family, data_or_None) -- the "theirs" analog of
    _iter_our_result_files() above, same reason (shared by the
    predictions loader and compute_their_coverage()). When more than one
    timestamped run exists for a (site, family, model), the LATEST is
    used -- their own run_openai.py's
    `stamp = datetime.now().strftime("%Y%m%d-%H%M%S")` sorts correctly as
    a plain string, so the lexicographically-last glob match is always
    the most recent run, no datetime parsing needed."""
    for site in sites:
        for family in PETS_FAMILIES:
            model_dir = os.path.join(agent_output_dir, site, f"{family}{THEIRS_RUN_TYPE_SUFFIX}", model)
            run_dir = latest_timestamped_run_dir(model_dir)
            result_path = os.path.join(run_dir, THEIRS_RESULT_FILENAME) if run_dir else None
            if not result_path or not os.path.isfile(result_path):
                yield site, family, None
                continue
            with open(result_path, "r", encoding="utf-8") as f:
                yield site, family, json.load(f)


def load_their_results(agent_output_dir: str, model: str, sites: List[str]) -> Dict[Tuple[str, str], Dict]:
    """The PETs artifact's own output --
    agent_output/<site>/<family>_few_shot_role_prompting_with_CoT/<model>/
    <timestamp>/final_result.json."""
    results: Dict[Tuple[str, str], Dict] = {}
    for site, _family, data in _iter_their_result_files(agent_output_dir, model, sites):
        if data is None:
            continue
        for match in data.get("dark_patterns_detected") or []:
            results[(site, match["pattern_name"])] = {
                "status": _normalize_status(match["status"]),
                "matching_confidence": match.get("matching_confidence"),
            }
    return results


def compute_their_coverage(agent_output_dir: str, model: str, sites: List[str]) -> Dict:
    """Coverage/completion table for the PETs artifact's own output -- see
    compute_our_coverage()'s docstring for the exact shape; identical
    semantics, over agent_output/ instead of storage/."""
    return _coverage_from_result_files(_iter_their_result_files(agent_output_dir, model, sites), sites)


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

    **Fix 3 (corrects the prior, deliberate "exclude" behavior):** a
    ground-truth row with NO matching prediction (the tool never
    produced an entry for that site/pattern -- e.g. a crashed run, or a
    family never built/ingested) is now scored as the tool's own
    "not_found" -- i.e. a ground-truth "found" row with no prediction
    becomes a FN, and a ground-truth "not_found" row with no prediction
    becomes a TN. The prior version excluded these rows from every count
    entirely, which silently rewarded a tool for simply never answering;
    "the tool never said anything" and "the tool correctly said
    not_found" are different events in reality, but a tool that
    systematically fails to produce output for the patterns it would
    have gotten wrong must not score better than one that tried and
    failed. `missing` is still returned (now purely informational, for
    the coverage/completion report -- see compute_our_coverage()/
    compute_their_coverage() below -- not as an exclusion list)."""
    # Normalized lookup built from whatever predictions dict was passed in
    # (fix 3) -- so a (site, pattern_name) key with different case/
    # whitespace than the ground-truth row's own spelling still joins
    # correctly, regardless of which loader (or a hand-built dict, in a
    # test) produced `predictions`. Last write wins on a normalized-key
    # collision (two raw spellings of the same site/pattern in one
    # predictions dict) -- an edge case no real loader can produce today.
    normalized_predictions = {
        (site, _normalize_pattern_key(pattern)): prediction for (site, pattern), prediction in predictions.items()
    }

    by_pattern: Dict[str, Dict[str, int]] = {}
    missing: List[Dict] = []

    for row in ground_truth_rows:
        pattern = row["pattern"]
        prediction = normalized_predictions.get((row["site"], _normalize_pattern_key(pattern)))
        bucket = by_pattern.setdefault(pattern, {"tp": 0, "fp": 0, "fn": 0, "tn": 0})
        if prediction is None:
            missing.append({"site": row["site"], "pattern": pattern})
            pred_found = False  # scored as the tool's "not_found" -- see docstring above
        else:
            pred_found = prediction["status"] == "found"

        gt_found = row["label"] == "found"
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
