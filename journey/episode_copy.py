"""Copies a stored episode into a labelled, fully independent sibling
(Layer 2) -- the fix judge.py needs for the PETs-comparison pilot's 2x2
design: running the Stage-2 LLM pass twice against the SAME recorded
episode, once per model, without either run's ingest silently replacing
the other's.

journey/mechanism_verdict_ingest.py replaces any existing (role,
attribute) entry in episode.mechanism_verdict.entries on re-ingest, by
design ("the current manual verdict for that role, not a growing log" --
see that module's own docstring). That's the right behavior for its own
job, but it means two different models' Stage-2 passes against the same
episode_id would overwrite each other's verdicts (and, separately,
llm/payload_builder.py's build_payload() always wipes
payload/<episode_id>/<role>/... on rebuild, so response.json/usage.json
would collide too). Rather than changing either of those replace
semantics -- which journey/verdict_reconciliation.py and
journey/episode_output_builder.py both already depend on meaning exactly
one LLM verdict per attribute -- this module makes the two models'
*episode_id*s different instead: storage/<episode_id>/ is copied to
storage/<episode_id>__<label>/, and the copy's own episode.episode_id
field is rewritten to match, so every downstream path
(llm/payload_builder.py's payload_dir, run_manifest.json's audit_id) is
self-consistent and never collides with the original or with another
label's copy.

A plain filesystem copy, not a schema-aware transform: this module reads/
writes episode.json and run_manifest.json as plain JSON, it does not call
journey/schema_migration.py's load_episode()/validate_v2() -- the source
episode was already validated when IT was last written; copying it adds
no new content to validate, only new file paths.
"""

import json
import os
import shutil
from typing import Optional

from journey.manifest import MANIFEST_FILENAME
from recorder.interactive_v2 import EPISODE_FILENAME


class EpisodeCopyError(ValueError):
    """The source episode directory (or its episode.json) doesn't exist
    or isn't shaped the way a copy operation needs."""


def labelled_episode_id(episode_id: str, label: str) -> str:
    return f"{episode_id}__{label}"


def copy_episode_for_label(
    storage_dir: str, episode_id: str, label: str, force: bool = False
) -> str:
    """Returns the labelled copy's episode directory path.

    Idempotent by default (force=False): if storage/<episode_id>__<label>/
    already exists, it is reused as-is and NOT re-copied -- matching every
    other stage in this pipeline's "safe to re-run" convention, and letting
    a judge.py run resume a partially-completed Stage-2 pass against the
    SAME copy rather than starting over (the per-episode LLM call budget in
    llm/api_client.py is itself keyed by episode directory, so resuming
    against the same copy is what makes that budget meaningful here).
    force=True deletes and recreates the copy from the CURRENT source --
    use when the source episode has since been re-extracted/re-attributed
    and the copy needs to pick that up.
    """
    if not label:
        raise EpisodeCopyError("label must be a non-empty string")

    source_dir = os.path.join(storage_dir, episode_id)
    source_episode_path = os.path.join(source_dir, EPISODE_FILENAME)
    if not os.path.isfile(source_episode_path):
        raise EpisodeCopyError(f"source episode not found: {source_episode_path}")

    new_episode_id = labelled_episode_id(episode_id, label)
    dest_dir = os.path.join(storage_dir, new_episode_id)

    if os.path.isdir(dest_dir):
        if not force:
            return dest_dir
        shutil.rmtree(dest_dir)

    shutil.copytree(source_dir, dest_dir)
    _rewrite_episode_id(dest_dir, new_episode_id)
    _rewrite_manifest_audit_id(dest_dir, new_episode_id)
    return dest_dir


def _rewrite_episode_id(episode_dir: str, new_episode_id: str) -> None:
    episode_path = os.path.join(episode_dir, EPISODE_FILENAME)
    with open(episode_path, "r", encoding="utf-8") as f:
        episode = json.load(f)
    episode.setdefault("episode", {})["episode_id"] = new_episode_id
    with open(episode_path, "w", encoding="utf-8") as f:
        json.dump(episode, f, indent=2)


def _rewrite_manifest_audit_id(episode_dir: str, new_episode_id: str) -> None:
    manifest_path = os.path.join(episode_dir, MANIFEST_FILENAME)
    if not os.path.isfile(manifest_path):
        return  # not every episode folder has one (e.g. pre-manifest-era data) -- nothing to rewrite
    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)
    manifest["audit_id"] = new_episode_id
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)
