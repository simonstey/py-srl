"""Verify the pinned W3C mirror offline, including unreferenced fixtures."""

import hashlib
import json
from pathlib import Path


def test_pinned_checksums() -> None:
    root = Path(__file__).parent
    metadata = json.loads((root / "w3c-baseline.json").read_text(encoding="utf8"))
    tree = "shacl12-test-suite/tests/sparql-rl/"
    expected = {p: h for p, h in metadata["sha256"].items() if p.startswith(tree)}
    assert len(expected) == metadata["files"]
    assert {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in (root / tree).rglob("*")
        if p.is_file()
    } == expected
