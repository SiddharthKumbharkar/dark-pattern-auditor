"""Novel-findings two-tier evaluation (Layer 2) -- see
PLAN_PETS_COMPARISON.md section 11.6a. Pure post-hoc analysis over
already-ingested `coordinator` responses: no Playwright, no LLM call of
its own, no new judgement -- it only filters and tallies what
journey/verdict_output_builder.py::coordinator_pattern_combinations()
already produced on every judged episode, independent of the
PETs-comparison work entirely.

Why this exists: journey/pets_scorer.py can only ever compare agreement
on the SAME 10 PoPETs pattern names, by construction (both our
`pets_family` role and the PETs artifact itself are constrained to that
exact vocabulary) -- it can never show something new. The `coordinator`
role's own `pattern_combinations` names patterns in OPEN vocabulary
(free-text `pattern_name`/`description`, built from which attributes
co-fired in the same ui_region) -- this is the actual mechanism capable
of surfacing a finding the PoPETs taxonomy has no slot for. An
unvalidated "found N more patterns" count is not a defensible research
claim on its own (unverified LLM output, hallucination risk) -- every
candidate here still needs a human annotator's classification, same
rigor as labeling ground_truth_pets_comparison.csv already requires.

Two independent pieces:
  1. extract_candidate_novel_findings() / write_novel_findings_template()
     -- pulls grounded candidates out of one episode and appends them to
     a shared annotation CSV.
  2. load_novel_findings_annotations() / summarize_novel_findings() --
     reads the CSV back once a human has filled in `classification`
     (and `overlaps_pattern` where relevant) and tallies the result.
"""

import csv
import os
from typing import Dict, List

from journey.pets_mapping_builder import load_pets_attribute_mapping
from journey.verdict_output_builder import coordinator_pattern_combinations

CSV_FIELDNAMES = [
    "site", "model", "episode_id", "ui_region", "pattern_name", "description",
    "attributes", "classification", "overlaps_pattern", "annotator", "date", "notes",
]

CLASSIFICATIONS = ("novel", "overlaps_existing", "noise")


class NovelFindingsError(ValueError):
    pass


def _all_valid_pattern_names() -> set:
    mapping = load_pets_attribute_mapping()
    names = set()
    for family in mapping["families"].values():
        names.update(family["patterns"])
    return names


def extract_candidate_novel_findings(episode: Dict) -> List[Dict]:
    """Grounding filter (section 11.6a's admission rule 1): an entry
    with `visual_claim_unverified: true` is excluded outright -- the
    coordinator's response schema has no evidence-pointer mechanism for
    this role, so an entry making an unverified visual claim has no
    evidence trail at all and isn't admissible as a candidate finding.
    Returns plain dicts: {ui_region, pattern_name, description,
    attributes, visual_claim_unverified} -- the last kept (always
    False here) as an audit trail that the filter actually ran, not
    silently dropped."""
    candidates = []
    for entry in coordinator_pattern_combinations(episode):
        if entry.get("visual_claim_unverified"):
            continue
        candidates.append({
            "ui_region": entry.get("ui_region"),
            "pattern_name": entry.get("pattern_name"),
            "description": entry.get("description"),
            "attributes": list(entry.get("attributes") or []),
            "visual_claim_unverified": False,
        })
    return candidates


def _existing_keys(path: str) -> set:
    if not os.path.isfile(path):
        return set()
    keys = set()
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            keys.add((row.get("site"), row.get("model"), row.get("episode_id"), row.get("ui_region"), row.get("pattern_name")))
    return keys


def write_novel_findings_template(
    path: str, site: str, model: str, episode_id: str, findings: List[Dict]
) -> int:
    """Appends one starter row per candidate finding (classification/
    overlaps_pattern/annotator/date/notes left blank for a human to
    fill in) -- idempotent accumulation into one shared CSV across
    episodes/sites: re-running this for the SAME episode does not
    duplicate rows already present (keyed on site+model+episode_id+
    ui_region+pattern_name), same "safe to re-run" convention every
    other stage in this pipeline follows. Returns the number of NEW
    rows actually written."""
    existing = _existing_keys(path)
    is_new_file = not os.path.isfile(path)

    rows_to_write = []
    for finding in findings:
        key = (site, model, episode_id, finding["ui_region"], finding["pattern_name"])
        if key in existing:
            continue
        rows_to_write.append({
            "site": site,
            "model": model,
            "episode_id": episode_id,
            "ui_region": finding["ui_region"],
            "pattern_name": finding["pattern_name"],
            "description": finding["description"],
            "attributes": ";".join(finding["attributes"]),
            "classification": "",
            "overlaps_pattern": "",
            "annotator": "",
            "date": "",
            "notes": "",
        })
        existing.add(key)

    if not rows_to_write:
        return 0

    with open(path, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDNAMES)
        if is_new_file:
            writer.writeheader()
        writer.writerows(rows_to_write)
    return len(rows_to_write)


def load_novel_findings_annotations(path: str) -> List[Dict]:
    """One dict per CSV row, validated at load time (same convention as
    journey/pets_scorer.py::load_ground_truth()): `classification` must
    be one of CLASSIFICATIONS or blank (not yet annotated);
    `overlaps_pattern` must be a real PoPETs pattern name when
    classification is "overlaps_existing", and must be blank
    otherwise."""
    valid_patterns = _all_valid_pattern_names()
    rows: List[Dict] = []
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for i, row in enumerate(reader, start=2):  # row 1 is the header
            classification = (row.get("classification") or "").strip()
            overlaps_pattern = (row.get("overlaps_pattern") or "").strip()
            if classification and classification not in CLASSIFICATIONS:
                raise NovelFindingsError(
                    f"{path}:{i}: classification {classification!r} must be blank or one of {CLASSIFICATIONS}"
                )
            if classification == "overlaps_existing" and not overlaps_pattern:
                raise NovelFindingsError(
                    f"{path}:{i}: classification is 'overlaps_existing' but overlaps_pattern is blank"
                )
            if classification != "overlaps_existing" and overlaps_pattern:
                raise NovelFindingsError(
                    f"{path}:{i}: overlaps_pattern is set ({overlaps_pattern!r}) but classification is "
                    f"{classification!r}, not 'overlaps_existing'"
                )
            if overlaps_pattern and overlaps_pattern not in valid_patterns:
                raise NovelFindingsError(
                    f"{path}:{i}: overlaps_pattern {overlaps_pattern!r} does not match any known pattern name"
                )
            rows.append(row)
    return rows


def summarize_novel_findings(rows: List[Dict]) -> Dict:
    """{"novel": N, "overlaps_existing": N, "noise": N, "unclassified": N,
    "total": N, "by_overlaps_pattern": {pattern_name: count}} -- THE
    number for the paper: of N grounded candidates, how many were
    independently confirmed as genuinely novel, how many were an
    existing PoPETs pattern under a different name, how many were
    rejected as unsupported. "unclassified" (blank classification) is
    tracked separately, never silently folded into "noise" -- an
    unannotated row is not the same claim as "an annotator judged this
    noise"."""
    counts = {"novel": 0, "overlaps_existing": 0, "noise": 0, "unclassified": 0}
    by_overlaps_pattern: Dict[str, int] = {}
    for row in rows:
        classification = (row.get("classification") or "").strip()
        if classification in CLASSIFICATIONS:
            counts[classification] += 1
            if classification == "overlaps_existing":
                pattern = (row.get("overlaps_pattern") or "").strip()
                by_overlaps_pattern[pattern] = by_overlaps_pattern.get(pattern, 0) + 1
        else:
            counts["unclassified"] += 1
    return {**counts, "total": len(rows), "by_overlaps_pattern": by_overlaps_pattern}
