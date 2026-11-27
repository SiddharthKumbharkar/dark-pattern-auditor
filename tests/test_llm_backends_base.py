"""llm/backends/base.py::read_payload() -- the prompt_specific.txt append
(judge_v2's two-physical-file prompt-caching split, PLAN_JUDGE_V2.md)."""

import json
import os

from llm.backends.base import read_payload


def _write(payload_dir, name, content):
    with open(os.path.join(payload_dir, name), "w", encoding="utf-8") as f:
        f.write(content)


def test_prompt_specific_txt_is_appended_after_prompt_txt_when_present(tmp_path):
    _write(tmp_path, "prompt.txt", "SHARED PART")
    _write(tmp_path, "prompt_specific.txt", "SPECIFIC PART")
    _write(tmp_path, "evidence_summary.json", "{}")
    prompt_text, _, _, _, _ = read_payload(str(tmp_path))
    assert prompt_text.startswith("SHARED PART")
    assert prompt_text.endswith("SPECIFIC PART")
    assert prompt_text.index("SHARED PART") < prompt_text.index("SPECIFIC PART")


def test_prompt_specific_txt_absent_is_a_no_op_for_every_other_role(tmp_path):
    _write(tmp_path, "prompt.txt", "ONLY PART")
    _write(tmp_path, "evidence_summary.json", "{}")
    prompt_text, _, _, _, _ = read_payload(str(tmp_path))
    assert prompt_text == "ONLY PART"


def test_prompt_id_falls_back_to_pattern_when_no_attribute_or_family(tmp_path):
    _write(tmp_path, "prompt.txt", "p")
    _write(tmp_path, "prompt_specific.txt", "s")
    _write(tmp_path, "evidence_summary.json", "{}")
    manifest = {"role": "pets_pattern", "attribute": None, "family": None, "pattern": "Conflicting Information"}
    with open(os.path.join(tmp_path, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f)
    _, _, _, _, prompt_id = read_payload(str(tmp_path))
    assert prompt_id == "pets_pattern/Conflicting Information"
