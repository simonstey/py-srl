"""Run every pinned W3C test at its actual processing stage."""

from collections import Counter
from pathlib import Path

import pytest
import run_shacl_rules_tests as runner

ROOT = Path(__file__).parent / "shacl12-test-suite"
CASES = runner.collect_tests(ROOT, include_extensions=False)
ENGINE = runner.SHACLRulesTestRunner(ROOT)


def test_pinned_manifest() -> None:
    assert Counter(str(t.uri).rsplit("/", 2)[-2] for t in CASES) == dict(
        syntax=212, wellformed=86, stratification=21, eval=66, eval2=4, examples=5
    )
    assert len({t.uri for t in CASES}) == 394


@pytest.mark.parametrize("case", CASES, ids=lambda t: t.name)
def test_official(case: runner.TestEntry) -> None:
    result = ENGINE.run_test(case)
    assert result.outcome == runner.TestOutcome.PASSED, result.message
