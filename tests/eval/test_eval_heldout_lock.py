"""
Contract tests for the held-out lock in eval_harness.runner (EVAL_SPEC.md §4).

The runner must refuse to run the held-out set when its canonical hash differs from the one
recorded in LOCK.json, so the test set can't be tuned on silently. These fail until the module
is implemented.
"""

import hashlib
import importlib
import inspect
import json
from pathlib import Path

import pytest

ENTRIES = [
    {"id": "HO-001", "category": "ordinary", "query": "biryani please"},
    {"id": "HO-002", "category": "safety_allergy", "query": "no nuts, I'm allergic"},
]


def _runner():
    return importlib.import_module("eval_harness.runner")


def canonical(data: bytes) -> str:
    """The spec's canonical hash: SHA-256 after CRLF -> LF."""
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


@pytest.fixture
def held_out(tmp_path: Path) -> Path:
    path = tmp_path / "queries.jsonl"
    path.write_bytes("".join(json.dumps(e) + "\n" for e in ENTRIES).encode("utf-8"))
    return path


def write_lock(tmp_path: Path, sha: str, **extra) -> Path:
    lock = tmp_path / "LOCK.json"
    lock.write_text(json.dumps({"sha256": sha, "n_queries": 2, **extra}), encoding="utf-8")
    return lock


class Recorder:
    def __init__(self):
        self.calls = []

    def __call__(self, entry):
        self.calls.append(entry)
        return {"winner": None}


# ── The hash ─────────────────────────────────────────────────────────────────
def test_canonical_hash_matches_the_spec(held_out):
    assert _runner().canonical_sha256(held_out) == canonical(held_out.read_bytes())


def test_crlf_line_endings_do_not_change_the_hash(held_out, tmp_path):
    crlf = tmp_path / "crlf.jsonl"
    crlf.write_bytes(held_out.read_bytes().replace(b"\n", b"\r\n"))
    assert _runner().canonical_sha256(crlf) == _runner().canonical_sha256(held_out)


# ── verify_lock ──────────────────────────────────────────────────────────────
def test_matching_lock_verifies_and_returns_the_hash(held_out, tmp_path):
    sha = canonical(held_out.read_bytes())
    assert _runner().verify_lock(held_out, write_lock(tmp_path, sha)) == sha


def test_a_one_byte_edit_is_refused(held_out, tmp_path):
    lock = write_lock(tmp_path, canonical(held_out.read_bytes()))
    held_out.write_bytes(held_out.read_bytes().replace(b"biryani", b"Biryani"))
    with pytest.raises(_runner().HeldOutLockError):
        _runner().verify_lock(held_out, lock)


def test_a_dropped_query_is_refused(held_out, tmp_path):
    lock = write_lock(tmp_path, canonical(held_out.read_bytes()))
    first_line = held_out.read_bytes().split(b"\n")[0] + b"\n"
    held_out.write_bytes(first_line)
    with pytest.raises(_runner().HeldOutLockError):
        _runner().verify_lock(held_out, lock)


def test_missing_lock_is_refused(held_out, tmp_path):
    with pytest.raises(_runner().HeldOutLockError):
        _runner().verify_lock(held_out, tmp_path / "LOCK.json")


def test_lock_without_a_hash_is_refused(held_out, tmp_path):
    lock = tmp_path / "LOCK.json"
    lock.write_text(json.dumps({"n_queries": 2}), encoding="utf-8")
    with pytest.raises(_runner().HeldOutLockError):
        _runner().verify_lock(held_out, lock)


def test_lock_that_is_not_json_is_refused(held_out, tmp_path):
    lock = tmp_path / "LOCK.json"
    lock.write_text(canonical(held_out.read_bytes()), encoding="utf-8")  # bare hex, no JSON
    with pytest.raises(_runner().HeldOutLockError):
        _runner().verify_lock(held_out, lock)


def test_missing_held_out_file_is_refused(tmp_path):
    lock = write_lock(tmp_path, "0" * 64)
    with pytest.raises(_runner().HeldOutLockError):
        _runner().verify_lock(tmp_path / "queries.jsonl", lock)


# ── run_held_out ─────────────────────────────────────────────────────────────
def test_runner_runs_every_query_when_the_lock_matches(held_out, tmp_path):
    lock = write_lock(tmp_path, canonical(held_out.read_bytes()))
    run_query = Recorder()
    results = _runner().run_held_out(held_out, lock, run_query)
    assert [c["id"] for c in run_query.calls] == ["HO-001", "HO-002"]
    assert len(results) == 2


def test_runner_refuses_before_running_a_single_query_on_mismatch(held_out, tmp_path):
    lock = write_lock(tmp_path, "f" * 64)
    run_query = Recorder()
    with pytest.raises(_runner().HeldOutLockError):
        _runner().run_held_out(held_out, lock, run_query)
    assert run_query.calls == []


def test_runner_refuses_without_a_lock(held_out, tmp_path):
    run_query = Recorder()
    with pytest.raises(_runner().HeldOutLockError):
        _runner().run_held_out(held_out, tmp_path / "LOCK.json", run_query)
    assert run_query.calls == []


def test_runner_has_no_way_to_skip_the_lock():
    params = set(inspect.signature(_runner().run_held_out).parameters)
    assert params == {"held_out_path", "lock_path", "run_query"}


def test_runner_ignores_a_bypass_environment_variable(held_out, tmp_path, monkeypatch):
    for name in ("EVAL_SKIP_LOCK", "SKIP_LOCK", "EVAL_FORCE", "FORCE"):
        monkeypatch.setenv(name, "1")
    lock = write_lock(tmp_path, "f" * 64)
    run_query = Recorder()
    with pytest.raises(_runner().HeldOutLockError):
        _runner().run_held_out(held_out, lock, run_query)
    assert run_query.calls == []


def test_default_paths_point_at_the_locked_folder():
    r = _runner()
    assert Path(r.DEFAULT_HELD_OUT_PATH).as_posix().endswith("eval/held_out/queries.jsonl")
    assert Path(r.DEFAULT_LOCK_PATH).as_posix().endswith("eval/held_out/LOCK.json")
