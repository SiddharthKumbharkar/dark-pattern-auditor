"""journey/episode_copy.py -- the per-model episode copy judge.py uses to
avoid the mechanism_verdict/payload replace-on-reingest collision (see
that module's own docstring and PLAN_PETS_COMPARISON.md's Decision 2).
"""

import json
import os

import pytest

from journey.episode_copy import EpisodeCopyError, copy_episode_for_label, labelled_episode_id


def _write_minimal_episode(storage_dir, episode_id):
    episode_dir = os.path.join(storage_dir, episode_id)
    os.makedirs(episode_dir)
    episode = {
        "schema_version": 2,
        "episode": {"episode_id": episode_id, "site_id": "example.com"},
        "steps": [{"step_id": 1}],
    }
    with open(os.path.join(episode_dir, "episode.json"), "w", encoding="utf-8") as f:
        json.dump(episode, f)
    with open(os.path.join(episode_dir, "run_manifest.json"), "w", encoding="utf-8") as f:
        json.dump({"audit_id": episode_id, "operator": "test"}, f)
    with open(os.path.join(episode_dir, "steps.jsonl"), "w", encoding="utf-8") as f:
        f.write('{"step_id": 1}\n')
    return episode_dir


def test_labelled_episode_id_format():
    assert labelled_episode_id("episode_123", "gpt5") == "episode_123__gpt5"


def test_missing_source_raises():
    with pytest.raises(EpisodeCopyError, match="not found"):
        copy_episode_for_label("/nonexistent/storage", "episode_123", "gpt5")


def test_empty_label_raises(tmp_path):
    storage_dir = str(tmp_path)
    _write_minimal_episode(storage_dir, "ep1")
    with pytest.raises(EpisodeCopyError, match="label"):
        copy_episode_for_label(storage_dir, "ep1", "")


def test_copy_creates_sibling_directory_with_every_file(tmp_path):
    storage_dir = str(tmp_path)
    _write_minimal_episode(storage_dir, "ep1")

    dest = copy_episode_for_label(storage_dir, "ep1", "gpt5")

    assert dest == os.path.join(storage_dir, "ep1__gpt5")
    assert os.path.isfile(os.path.join(dest, "episode.json"))
    assert os.path.isfile(os.path.join(dest, "steps.jsonl"))
    # the source is untouched
    with open(os.path.join(storage_dir, "ep1", "episode.json"), encoding="utf-8") as f:
        assert json.load(f)["episode"]["episode_id"] == "ep1"


def test_copy_rewrites_episode_id_in_the_copy_only(tmp_path):
    storage_dir = str(tmp_path)
    _write_minimal_episode(storage_dir, "ep1")

    dest = copy_episode_for_label(storage_dir, "ep1", "luna")

    with open(os.path.join(dest, "episode.json"), encoding="utf-8") as f:
        copied = json.load(f)
    assert copied["episode"]["episode_id"] == "ep1__luna"
    # every other field survives untouched
    assert copied["episode"]["site_id"] == "example.com"
    assert copied["steps"] == [{"step_id": 1}]


def test_copy_rewrites_manifest_audit_id(tmp_path):
    storage_dir = str(tmp_path)
    _write_minimal_episode(storage_dir, "ep1")

    dest = copy_episode_for_label(storage_dir, "ep1", "gpt5")

    with open(os.path.join(dest, "run_manifest.json"), encoding="utf-8") as f:
        manifest = json.load(f)
    assert manifest["audit_id"] == "ep1__gpt5"
    assert manifest["operator"] == "test"  # untouched


def test_copy_without_manifest_does_not_crash(tmp_path):
    storage_dir = str(tmp_path)
    episode_dir = _write_minimal_episode(storage_dir, "ep1")
    os.remove(os.path.join(episode_dir, "run_manifest.json"))

    dest = copy_episode_for_label(storage_dir, "ep1", "gpt5")
    assert not os.path.isfile(os.path.join(dest, "run_manifest.json"))


# -- idempotency: a second call reuses the existing copy, force= recreates --


def test_second_call_without_force_reuses_existing_copy(tmp_path):
    storage_dir = str(tmp_path)
    _write_minimal_episode(storage_dir, "ep1")
    dest = copy_episode_for_label(storage_dir, "ep1", "gpt5")

    marker_path = os.path.join(dest, "marker.txt")
    with open(marker_path, "w", encoding="utf-8") as f:
        f.write("resumed stage-2 progress lives here")

    dest_again = copy_episode_for_label(storage_dir, "ep1", "gpt5")
    assert dest_again == dest
    assert os.path.isfile(marker_path)  # not wiped -- the copy was reused, not recreated


def test_force_recreates_the_copy_from_the_current_source(tmp_path):
    storage_dir = str(tmp_path)
    _write_minimal_episode(storage_dir, "ep1")
    dest = copy_episode_for_label(storage_dir, "ep1", "gpt5")
    marker_path = os.path.join(dest, "marker.txt")
    with open(marker_path, "w", encoding="utf-8") as f:
        f.write("stale")

    dest_again = copy_episode_for_label(storage_dir, "ep1", "gpt5", force=True)
    assert dest_again == dest
    assert not os.path.isfile(marker_path)  # wiped and recopied


# -- two labels against the same source never collide -----------------------


def test_two_labels_produce_independent_copies(tmp_path):
    storage_dir = str(tmp_path)
    _write_minimal_episode(storage_dir, "ep1")

    gpt5_dir = copy_episode_for_label(storage_dir, "ep1", "gpt5")
    luna_dir = copy_episode_for_label(storage_dir, "ep1", "luna")

    assert gpt5_dir != luna_dir
    with open(os.path.join(gpt5_dir, "episode.json"), encoding="utf-8") as f:
        assert json.load(f)["episode"]["episode_id"] == "ep1__gpt5"
    with open(os.path.join(luna_dir, "episode.json"), encoding="utf-8") as f:
        assert json.load(f)["episode"]["episode_id"] == "ep1__luna"
