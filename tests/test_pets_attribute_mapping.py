"""Sanity checks on config/pets_attribute_mapping.v1.yaml -- the routing
table PLAN_PETS_COMPARISON.md's item A (the pattern judge, step 4) will
read. No loader module exists yet (that's step 4's job); this just keeps
the committed YAML honest: well-formed, every attribute name real,
`restriction` never present, and every pattern name matches the vendored
PETs taxonomy's own vocabulary (hardcoded here as plain string literals,
not read from the PETs artifact's own repo path -- this repo's test suite
must stay self-contained, see every other test file's own convention).
"""

import os

import pytest
import yaml

from attribute_agents.base import ATTRIBUTES
from config.settings import PROJECT_ROOT

MAPPING_PATH = os.path.join(PROJECT_ROOT, "config", "pets_attribute_mapping.v1.yaml")

# Exact "name" fields from prompts/few_shot_role_prompting_with_CoT/
# {sneaking,interface_interference,obstruction}.json in the PETs artifact
# (/Users/siddharthkumbharkar/Pets Tool/agentic-dark-pattern-audits/) --
# the taxonomy this mapping routes evidence for.
_EXPECTED_PATTERNS_BY_FAMILY = {
    "sneaking": {"Conflicting Information", "Information Without Context", "Forced Registration"},
    "interface_interference": {"Hidden Information", "Visual Prominence", "Feedforward Ambiguity"},
    "obstruction": {"Dead Ends", "Creating Barriers", "Adding Steps", "Privacy Mazes"},
}


@pytest.fixture(scope="module")
def mapping():
    with open(MAPPING_PATH, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def test_mapping_file_exists_and_parses(mapping):
    assert mapping["version"] == 1
    assert set(mapping["families"]) == set(_EXPECTED_PATTERNS_BY_FAMILY)


@pytest.mark.parametrize("family", sorted(_EXPECTED_PATTERNS_BY_FAMILY))
def test_pattern_names_match_the_vendored_taxonomy_exactly(mapping, family):
    actual = set(mapping["families"][family]["patterns"])
    assert actual == _EXPECTED_PATTERNS_BY_FAMILY[family]


def test_restriction_never_appears_in_any_attributes_list(mapping):
    # attribute_agents/restriction.py hard-requires a paired episode and
    # is not_assessable on every row of an unpaired CCPA-access recording
    # -- see PLAN_PETS_COMPARISON.md's Decision 5. Checked against the
    # PARSED attributes lists (not raw YAML text, which legitimately
    # mentions "attribute_agents/restriction.py" in a comment explaining
    # the exclusion).
    for family in mapping["families"].values():
        for pattern in family["patterns"].values():
            assert "restriction" not in pattern["attributes"]


def test_every_referenced_attribute_is_a_real_attribute(mapping):
    for family in mapping["families"].values():
        for pattern in family["patterns"].values():
            for attribute in pattern["attributes"]:
                assert attribute in ATTRIBUTES, f"{attribute!r} is not a real attribute_agents.base.ATTRIBUTES member"


def test_every_pattern_has_at_least_one_attribute_or_signal(mapping):
    for family_name, family in mapping["families"].items():
        for pattern_name, pattern in family["patterns"].items():
            assert pattern["attributes"] or pattern["signals"], (
                f"{family_name}/{pattern_name} routes NO evidence at all -- the pattern judge "
                f"would have nothing to look at."
            )
