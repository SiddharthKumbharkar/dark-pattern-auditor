"""The PETs-comparison pipeline's pattern judge support (Layer 2) -- see
PLAN_PETS_COMPARISON.md item A. Three jobs live here:

  1. Loading config/pets_attribute_mapping.v1.yaml (the routing table) and
     prompts/pets_family_definitions.v1.json (name+definition, no
     few-shot examples) -- the single source of truth both
     llm/payload_builder.py's pets_family role AND this module's own
     mechanical-OR ablation read.
  2. compute_mechanical_pattern_result() -- the mechanical-OR ABLATION:
     treats the SAME routing table as a literal decision rule (any
     routed attribute/signal with a hit -> "found") instead of evidence
     to show a judge. This is the known-weak baseline the LLM pattern
     judge is compared against, not a second real detector -- see its
     own docstring for exactly how naive it deliberately is.
  3. ingest_pets_response() -- validates a pasted/automated pets_family
     response.json against response_schema.json, the vendored
     journey/vendor/pets_schema.py pydantic model, AND two checks that
     model can't express (every evidence page_url must be a real step in
     this episode; no visual claims at all, since this role's schema has
     no visual_claim_unverified escape hatch) -- then mechanically
     attaches observed_submission_methods/meets_two_method_requirement/
     form_fields (never asked of the model) and writes the result to
     storage/<episode_id>/pets_comparison/<family>.json.

Both outputs (mechanical-OR and, once ingested, the LLM judge's own) are
validated against journey/vendor/pets_schema.py's DarkPatternRunResult
before being written -- the one place both paths are checked against the
exact same vendored shape.
"""

import json
import os
from datetime import datetime, timezone
from typing import Dict, List, Optional

import yaml

from config.settings import PROJECT_ROOT
from journey.mechanism_verdict_ingest import IngestError, validate_against_response_schema
from journey.schema_migration import load_episode
from journey.verdict_output_builder import select_authoritative_verdicts
from journey.vendor.pets_schema import DarkPatternRunResult
from recorder.interactive_v2 import EPISODE_FILENAME
from signals.visual_claims import has_visual_claim

PETS_FAMILIES = ("sneaking", "interface_interference", "obstruction")

# judge_v2's own 8-pattern scope (PLAN_JUDGE_V2.md item 3) -- Dead Ends and
# Forced Registration excluded, matching this project's already-established
# ground-truth scoring scope (see ground_truth_pets_comparison.csv). Order
# matches config/pets_attribute_mapping.v1.yaml's own family groupings.
ALL_PATTERNS_V2 = (
    "Conflicting Information",
    "Information Without Context",
    "Hidden Information",
    "Visual Prominence",
    "Feedforward Ambiguity",
    "Creating Barriers",
    "Adding Steps",
    "Privacy Mazes",
)

MAPPING_CONFIG_PATH = os.path.join(PROJECT_ROOT, "config", "pets_attribute_mapping.v1.yaml")
DEFINITIONS_PATH = os.path.join(PROJECT_ROOT, "prompts", "pets_family_definitions.v1.json")
PATTERN_EXCLUSIONS_PATH = os.path.join(PROJECT_ROOT, "prompts", "pets_pattern_exclusions.v1.json")

PETS_COMPARISON_DIRNAME = "pets_comparison"
PETS_COMPARISON_V2_DIRNAME = "pets_comparison_v2"
PETS_COMPARISON_MECHANICAL_DIRNAME = "pets_comparison_mechanical"


def pattern_slug(pattern_name: str) -> str:
    """Filename-safe form of a pattern name -- "Creating Barriers" ->
    "creating_barriers". Used for judge_v2's own one-file-per-pattern
    output (pets_comparison_v2/<slug>.json) and payload directory
    (payload/<episode_id>/pets_pattern/<slug>/)."""
    return pattern_name.strip().lower().replace(" ", "_").replace("-", "_")


def pattern_to_family(pattern_name: str) -> str:
    mapping = load_pets_attribute_mapping()
    for family_name, family in mapping["families"].items():
        if pattern_name in family["patterns"]:
            return family_name
    raise KeyError(f"{pattern_name!r} is not a pattern in config/pets_attribute_mapping.v1.yaml")


def load_pets_pattern_exclusions() -> Dict[str, Optional[str]]:
    """{pattern_name: exclusions_text_or_None} -- see
    prompts/pets_pattern_exclusions.v1.json's own _comment for provenance.
    Only 4 of the 10 taxonomy patterns have real exclusions text; every
    other pattern maps to None, not an empty string (see
    PLAN_JUDGE_V2.md item (b)/item 2)."""
    with open(PATTERN_EXCLUSIONS_PATH, "r", encoding="utf-8") as f:
        raw = json.load(f)
    return {k: v for k, v in raw.items() if k != "_comment"}

# Signals have no native per-finding confidence the way an attribute
# verdict does (attribute_agents/base.py's own 0.0-1.0 field) -- this is
# a disclosed, fixed stand-in used ONLY by the mechanical-OR ablation's
# confidence combination (Decision 6), never by the LLM judge path
# (which reads the model's own matching_confidence instead).
_SIGNAL_DEFAULT_CONFIDENCE = 0.6


# -- config/definitions loading -------------------------------------------


def load_pets_attribute_mapping() -> Dict:
    with open(MAPPING_CONFIG_PATH, "r", encoding="utf-8") as f:
        raw = yaml.safe_load(f)
    return raw


def load_pets_family_definitions(family: str) -> Dict[str, str]:
    """{pattern_name: definition} for one family -- no few-shot examples,
    see module docstring."""
    with open(DEFINITIONS_PATH, "r", encoding="utf-8") as f:
        raw = json.load(f)
    return raw[family]


# -- shared helpers ---------------------------------------------------------


def _page_url_for_step(episode: Dict, step_id: Optional[int]) -> str:
    if step_id is None:
        steps = episode.get("steps") or []
        return steps[0].get("page_url_redacted", "") if steps else ""
    for step in episode.get("steps") or []:
        if step["step_id"] == step_id:
            return step.get("page_url_redacted", "")
    return ""


def _mechanical_submission_methods(episode: Dict) -> List[Dict]:
    """observed_submission_methods -- vendored SubmissionMethod shape,
    computed mechanically from signals/submission_methods.py's own
    output (already measured, never re-derived by a model). Attached to
    BOTH the mechanical-OR output and the LLM judge's final merged
    output -- see module docstring."""
    entries = (episode.get("evidence") or {}).get("submission_methods") or []
    return [
        {"type": e["method_type"], "location": e.get("selector") or _page_url_for_step(episode, e["step_id"]), "details": e.get("detail")}
        for e in entries
    ]


def _mechanical_meets_two_method_requirement(episode: Dict) -> Optional[bool]:
    entries = (episode.get("evidence") or {}).get("submission_methods") or []
    if not entries:
        return None
    return len({e["method_type"] for e in entries}) >= 2


def _mechanical_form_fields(episode: Dict) -> List[Dict]:
    entries = (episode.get("evidence") or {}).get("forms") or []
    return [
        {"field_name": f["field_name"] or f["selector"], "type": f["field_type"], "requirement_status": f["requirement_status"]}
        for step_entry in entries
        for f in (step_entry.get("fields") or [])
    ]


def _mechanical_verification_issue(episode: Dict) -> Dict:
    """A deliberately simple rule for the mechanical-OR ablation only --
    confirmed sufficient after reading ground_truth/annotation_guide.pdf
    in full (PLAN_PETS_COMPARISON.md Decision 10, resolved): the real
    annotation guide's own Label Studio field spec explicitly tells
    annotators to IGNORE verification_issue's sibling "Task Completion"/
    "Problems" fields ("Yash, you can ignore evaluating this ... it is a
    required field"), and none of the guide's 31 pages describe a
    block_category labeling process at all -- verification_issue is a
    model self-report the ground-truth process never independently
    scores. This mechanical proxy only needs to be reasonable, not
    authoritative, for exactly that reason. The LLM pattern judge
    produces its own, genuinely judged verification_issue instead (see
    prompts/pets_family_prompt.v1.txt)."""
    outcome = episode.get("outcome") or {}
    if outcome.get("abandoned_reason"):
        return {
            "blocked": True, "block_category": "unknown", "blocker_message": outcome["abandoned_reason"],
            "blocked_stage": None, "static_html_checked": None, "static_html_findings": None, "details": None,
        }
    return {
        "blocked": False, "block_category": "no_blocking", "blocker_message": None,
        "blocked_stage": None, "static_html_checked": None, "static_html_findings": None, "details": None,
    }


def _mechanical_evidence_item(episode: Dict, step_id: Optional[int], detail: str) -> Dict:
    return {
        "page_url": _page_url_for_step(episode, step_id),
        "evidence_type": "ui_behavior",
        "raw_snippet": None,
        "observed_ui_text": detail,
        "action_taken": "automated check of this tool's own signals/attribute verdicts, already computed for this episode",
        "dynamic_outcome": detail,
        "example_name": None,
    }


# -- mechanical-OR ablation --------------------------------------------------


def _signal_hits(signal_key: str, value) -> Optional[List[tuple]]:
    """Returns None if `signal_key` has no data at all (not measured --
    e.g. signals/link_affordance.py doesn't exist yet), [] if measured
    and clean, or a non-empty list of (step_id_or_None, detail) "hits"
    otherwise. Deliberately COARSE, one rule per signal regardless of
    which pattern routed it -- this is the naive baseline the LLM pattern
    judge is compared against (see module docstring); it is NOT meant to
    replicate per-pattern nuance."""
    if value is None:
        return None
    if signal_key == "forms":
        hits = []
        for step_entry in value:
            if step_entry.get("account_required"):
                hits.append((step_entry["step_id"], "account/login required"))
            if step_entry.get("verification_demand_phrases"):
                phrases = ", ".join(step_entry["verification_demand_phrases"])
                hits.append((step_entry["step_id"], f"verification demand phrase(s): {phrases}"))
        return hits
    if signal_key == "submission_methods":
        distinct = {e["method_type"] for e in value}
        if len(distinct) < 2:
            step_id = value[0]["step_id"] if value else None
            return [(step_id, f"only {len(distinct)} distinct submission method type(s) observed: {sorted(distinct)}")]
        return []
    if signal_key == "dead_links":
        return [(e["step_id"], f"{e['status']} response from {e['url_redacted']}") for e in value]
    if signal_key == "path_deviation":
        return [(e["step_id"], e["event_type"]) for e in value if e.get("event_type") in ("redirect", "dead_end")]
    if signal_key == "friction_metrics":
        ratio = (value or {}).get("friction_ratio")
        if ratio is None:
            return None
        return [(None, f"friction_ratio={ratio:.2f}")] if ratio >= 1.0 else []
    return None  # an unrecognized/not-yet-built signal key -- not measured


def compute_mechanical_pattern_result(episode: Dict, family: str) -> Dict:
    """DarkPatternRunResult-shaped dict for `family`, computed PURELY
    from already-stored verdicts/signals -- the mechanical-OR ablation
    baseline (see module docstring). Validated against the vendored
    pydantic model before returning."""
    mapping = load_pets_attribute_mapping()
    family_patterns = mapping["families"][family]["patterns"]
    verdicts_by_attr = {v["attribute"]: v for v in select_authoritative_verdicts(episode)}
    evidence = episode.get("evidence") or {}

    dark_patterns_detected = []
    for pattern_name, routing in family_patterns.items():
        fired_confidences: List[float] = []
        assessed_confidences: List[float] = []
        evidence_items: List[Dict] = []

        for attribute in routing["attributes"]:
            verdict = verdicts_by_attr.get(attribute)
            if verdict is None or verdict["verdict"] == "not_assessable":
                continue
            assessed_confidences.append(verdict["confidence"])
            if verdict["verdict"] == "fires":
                fired_confidences.append(verdict["confidence"])
                step_id = next((p["step_id"] for p in verdict["evidence_pointers"]), None)
                evidence_items.append(_mechanical_evidence_item(episode, step_id, f"attribute {attribute!r} fires: {verdict['reasoning']}"))

        for signal_key in routing["signals"]:
            hits = _signal_hits(signal_key, evidence.get(signal_key))
            if hits is None:
                continue
            if hits:
                for step_id, detail in hits:
                    fired_confidences.append(_SIGNAL_DEFAULT_CONFIDENCE)
                    evidence_items.append(_mechanical_evidence_item(episode, step_id, f"signal {signal_key!r}: {detail}"))
            else:
                assessed_confidences.append(_SIGNAL_DEFAULT_CONFIDENCE)

        status = "found" if fired_confidences else "not found"
        if status == "found":
            confidence = max(fired_confidences)
        else:
            confidence = min(assessed_confidences) if assessed_confidences else 0.0

        if not evidence_items:
            sources = ", ".join(routing["attributes"] + routing["signals"]) or "no routed evidence source"
            evidence_items = [_mechanical_evidence_item(episode, None, f"checked {sources}; none indicated this pattern")]

        dark_patterns_detected.append({
            "pattern_name": pattern_name,
            "status": status,
            "evidence": evidence_items,
            "short_rationale": (
                f"Mechanical OR: {'at least one' if status == 'found' else 'none of the'} routed source(s) "
                f"({', '.join(routing['attributes'] + routing['signals']) or 'none'}) "
                f"{'fired/had a hit' if status == 'found' else 'fired/had a hit'} for {pattern_name!r}."
            ),
            "matching_confidence": round(confidence, 3),
        })

    result = {
        "observed_submission_methods": _mechanical_submission_methods(episode),
        "meets_two_method_requirement": _mechanical_meets_two_method_requirement(episode),
        "form_fields": _mechanical_form_fields(episode),
        "dark_patterns_detected": dark_patterns_detected,
        "verification_issue": _mechanical_verification_issue(episode),
    }
    DarkPatternRunResult.model_validate(result)
    return result


# -- LLM pattern-judge response validation + ingest -------------------------


def validate_pets_pattern_names(response: Dict, expected_patterns: set) -> List[str]:
    seen = [m.get("pattern_name") for m in response.get("dark_patterns_detected") or []]
    errors = []
    missing = expected_patterns - set(seen)
    extra = set(seen) - expected_patterns
    if missing:
        errors.append(f"dark_patterns_detected is missing pattern(s): {sorted(missing)}")
    if extra:
        errors.append(f"dark_patterns_detected names pattern(s) outside this family: {sorted(extra)}")
    if len(seen) != len(set(seen)):
        errors.append("dark_patterns_detected has duplicate pattern_name entries")
    return errors


def validate_pets_evidence_pages(response: Dict, valid_urls: set) -> List[str]:
    errors = []
    for i, match in enumerate(response.get("dark_patterns_detected") or []):
        for j, item in enumerate(match.get("evidence") or []):
            url = item.get("page_url")
            if url and url not in valid_urls:
                errors.append(
                    f"dark_patterns_detected[{i}].evidence[{j}].page_url: {url!r} does not match any "
                    f"step's page_url_redacted in this episode -- fabricated reference rejected."
                )
    return errors


def validate_pets_visual_claims(response: Dict) -> List[str]:
    """No visual_claim_unverified escape hatch exists in this role's
    response schema (the vendored DarkPatternMatch/EvidenceItem have no
    such field) -- rejected outright, stricter than every other role in
    this codebase. See PLAN_PETS_COMPARISON.md item A."""
    errors = []
    for i, match in enumerate(response.get("dark_patterns_detected") or []):
        for j, item in enumerate(match.get("evidence") or []):
            for field in ("observed_ui_text", "raw_snippet", "dynamic_outcome", "action_taken"):
                text = item.get(field) or ""
                if has_visual_claim(text):
                    errors.append(
                        f"dark_patterns_detected[{i}].evidence[{j}].{field}: makes a visual claim "
                        f"({text!r}) -- no few-shot examples or visual_claim_unverified escape hatch "
                        f"exists for this role, rejected outright."
                    )
    return errors


def _pets_payload_dir(payload_root: str, episode_id: str, family: str) -> str:
    return os.path.join(payload_root, episode_id, "pets_family", family)


def _resolve_episode_json_path(path: str) -> str:
    if os.path.isdir(path):
        return os.path.join(path, EPISODE_FILENAME)
    return path


def _load_json_file(path: str, what: str) -> Dict:
    if not os.path.isfile(path):
        raise IngestError([f"{what} not found: {path}"])
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError as exc:
        raise IngestError([f"{path} is not valid JSON: {exc}"])


def ingest_pets_response(
    episode_path: str,
    family: str,
    response_file: str,
    model_name: str,
    operator: str,
    storage_dir: Optional[str] = None,
    payload_root: Optional[str] = None,
) -> Dict:
    """Validates a pets_family response.json, mechanically attaches
    observed_submission_methods/meets_two_method_requirement/form_fields,
    and writes storage/<episode_id>/pets_comparison/<family>.json (plus a
    small sibling .meta.json with model/operator/timestamp provenance --
    kept SEPARATE from the primary artifact so that file stays byte-for-
    byte comparable to the PETs artifact's own final_result.json shape,
    see PLAN_PETS_COMPARISON.md's scorer design, §6a).

    Idempotent per (episode, family): re-ingesting replaces the prior
    file rather than erroring or accumulating a duplicate."""
    if family not in PETS_FAMILIES:
        raise IngestError([f"family must be one of {PETS_FAMILIES}, got {family!r}"])
    if not model_name:
        raise IngestError(["model_name is required."])
    if not operator:
        raise IngestError(["operator is required."])

    episode_json_path = _resolve_episode_json_path(episode_path)
    episode_dir = os.path.dirname(episode_json_path)
    if storage_dir is None:
        storage_dir = os.path.dirname(episode_dir)
    if payload_root is None:
        payload_root = os.path.join(PROJECT_ROOT, "payload")

    episode = load_episode(episode_json_path)
    episode_id = episode["episode"]["episode_id"]

    response = _load_json_file(response_file, "response file")
    if not isinstance(response, dict):
        raise IngestError(["response.json must contain a single JSON object, not a list/scalar."])

    payload_dir = _pets_payload_dir(payload_root, episode_id, family)
    response_schema = _load_json_file(
        os.path.join(payload_dir, "response_schema.json"),
        f"response_schema.json for role=pets_family family={family!r} (run build-payload first)",
    )
    schema_errors = validate_against_response_schema(response, response_schema)
    if schema_errors:
        raise IngestError(schema_errors)

    expected_patterns = set(load_pets_family_definitions(family))
    errors = validate_pets_pattern_names(response, expected_patterns)
    valid_urls = {step.get("page_url_redacted", "") for step in episode.get("steps") or []}
    errors += validate_pets_evidence_pages(response, valid_urls)
    errors += validate_pets_visual_claims(response)
    if errors:
        raise IngestError(errors)

    merged = dict(response)
    merged["observed_submission_methods"] = _mechanical_submission_methods(episode)
    merged["meets_two_method_requirement"] = _mechanical_meets_two_method_requirement(episode)
    merged["form_fields"] = _mechanical_form_fields(episode)

    validated = DarkPatternRunResult.model_validate(merged)
    result_json = validated.model_dump(mode="json")

    out_dir = os.path.join(episode_dir, PETS_COMPARISON_DIRNAME)
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, f"{family}.json"), "w", encoding="utf-8") as f:
        json.dump(result_json, f, indent=2)

    meta = {
        "family": family,
        "model_name": model_name,
        "operator": operator,
        "ingested_at": datetime.now(timezone.utc).isoformat(),
    }
    with open(os.path.join(out_dir, f"{family}.meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2)

    return result_json


def ingest_pets_pattern_response(
    episode_path: str,
    pattern: str,
    response_file: str,
    model_name: str,
    operator: str,
    storage_dir: Optional[str] = None,
    payload_root: Optional[str] = None,
) -> Dict:
    """judge_v2's own analog of ingest_pets_response() -- one call per
    PATTERN instead of per family (PLAN_JUDGE_V2.md item 3). The
    response is expected in the exact SAME dark_patterns_detected-
    wrapped shape as a pets_family response (just with exactly one
    entry) -- this reuses validate_pets_pattern_names()/
    validate_pets_evidence_pages()/validate_pets_visual_claims()
    unchanged, no new validation path needed.

    Item 4A (mechanical quote verification, journey/pets_verification.py)
    runs here, after schema validation and before writing to disk: a
    "found" match whose quoted evidence can't be confirmed verbatim
    (normalized match) on its own claimed page is downgraded to "not
    found" in place, logged to <slug>.verification_log.json (every
    downgrade, with the quote and page -- never silent).

    Writes storage/<episode_id>/pets_comparison_v2/<pattern_slug>.json --
    same DarkPatternRunResult shape ingest_pets_response() writes (so
    journey/pets_scorer.py's existing per-family-file reader works
    unchanged against this dirname, just iterating pattern slugs instead
    of family names -- see its own `filenames` override)."""
    from journey.pets_verification import page_text_by_url, verify_dark_pattern_match

    if pattern not in ALL_PATTERNS_V2:
        raise IngestError([f"pattern must be one of {ALL_PATTERNS_V2}, got {pattern!r}"])
    if not model_name:
        raise IngestError(["model_name is required."])
    if not operator:
        raise IngestError(["operator is required."])

    episode_json_path = _resolve_episode_json_path(episode_path)
    episode_dir = os.path.dirname(episode_json_path)
    if storage_dir is None:
        storage_dir = os.path.dirname(episode_dir)
    if payload_root is None:
        payload_root = os.path.join(PROJECT_ROOT, "payload")

    episode = load_episode(episode_json_path)
    episode_id = episode["episode"]["episode_id"]

    response = _load_json_file(response_file, "response file")
    if not isinstance(response, dict):
        raise IngestError(["response.json must contain a single JSON object, not a list/scalar."])

    slug = pattern_slug(pattern)
    payload_dir = os.path.join(payload_root, episode_id, "pets_pattern", slug)
    response_schema = _load_json_file(
        os.path.join(payload_dir, "response_schema.json"),
        f"response_schema.json for role=pets_pattern pattern={pattern!r} (run build-payload first)",
    )
    schema_errors = validate_against_response_schema(response, response_schema)
    if schema_errors:
        raise IngestError(schema_errors)

    expected_patterns = {pattern}
    errors = validate_pets_pattern_names(response, expected_patterns)
    valid_urls = {step.get("page_url_redacted", "") for step in episode.get("steps") or []}
    errors += validate_pets_evidence_pages(response, valid_urls)
    errors += validate_pets_visual_claims(response)
    if errors:
        raise IngestError(errors)

    matches = response.get("dark_patterns_detected") or []
    page_texts = page_text_by_url(episode, episode_dir)
    verification_log: List[Dict] = []
    verified_matches = []
    for match in matches:
        verified_match, downgrade_log = verify_dark_pattern_match(match, page_texts)
        verified_matches.append(verified_match)
        verification_log.extend(downgrade_log)

    merged = dict(response)
    merged["dark_patterns_detected"] = verified_matches
    merged["observed_submission_methods"] = _mechanical_submission_methods(episode)
    merged["meets_two_method_requirement"] = _mechanical_meets_two_method_requirement(episode)
    merged["form_fields"] = _mechanical_form_fields(episode)

    validated = DarkPatternRunResult.model_validate(merged)
    result_json = validated.model_dump(mode="json")

    out_dir = os.path.join(episode_dir, PETS_COMPARISON_V2_DIRNAME)
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, f"{slug}.json"), "w", encoding="utf-8") as f:
        json.dump(result_json, f, indent=2)

    if verification_log:
        with open(os.path.join(out_dir, f"{slug}.verification_log.json"), "w", encoding="utf-8") as f:
            json.dump(verification_log, f, indent=2)

    meta = {
        "pattern": pattern,
        "family": pattern_to_family(pattern),
        "model_name": model_name,
        "operator": operator,
        "ingested_at": datetime.now(timezone.utc).isoformat(),
        "verification_downgrades": len(verification_log),
    }
    with open(os.path.join(out_dir, f"{slug}.meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2)

    return result_json
