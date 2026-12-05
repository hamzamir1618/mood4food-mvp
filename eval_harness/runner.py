"""
The held-out lock (EVAL_SPEC.md §4). The held-out queries are run only when their hash matches
the one recorded when they were final, so the set can't be changed in silence. There is no way
round it: no parameter, no environment variable.
"""

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_HELD_OUT_PATH = ROOT / "eval" / "held_out" / "queries.jsonl"
DEFAULT_LOCK_PATH = ROOT / "eval" / "held_out" / "LOCK.json"


class HeldOutLockError(RuntimeError):
    """The held-out set doesn't match its lock, or one of them is missing."""


def canonical_sha256(path: Path) -> str:
    """SHA-256 of the file with CRLF read as LF, so Git on Windows doesn't trip the lock."""
    return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def verify_lock(held_out_path: Path, lock_path: Path) -> str:
    """The held-out set's hash, when it matches the lock. Raises HeldOutLockError otherwise."""
    held_out_path, lock_path = Path(held_out_path), Path(lock_path)
    if not lock_path.is_file():
        raise HeldOutLockError(f"no lock at {lock_path}")
    try:
        lock = json.loads(lock_path.read_text(encoding="utf-8"))
        recorded = lock["sha256"]
    except (ValueError, KeyError, TypeError) as exc:
        raise HeldOutLockError(f"the lock at {lock_path} can't be read: {exc}") from exc
    if not isinstance(recorded, str):
        raise HeldOutLockError("the lock's sha256 isn't a string")
    if not held_out_path.is_file():
        raise HeldOutLockError(f"no held-out set at {held_out_path}")
    actual = canonical_sha256(held_out_path)
    if actual != recorded:
        raise HeldOutLockError(
            "the held-out set has changed since it was locked. Results from a changed set "
            "aren't comparable; see eval/held_out/README.md for how a set is replaced."
        )
    return actual


def read_queries(path: Path) -> list[dict]:
    return [
        json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line
    ]


def run_held_out(held_out_path, lock_path, run_query) -> list:
    """Every held-out query through `run_query`, after the lock is checked and never before."""
    verify_lock(held_out_path, lock_path)
    return [run_query(entry) for entry in read_queries(held_out_path)]
