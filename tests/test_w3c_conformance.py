"""Run every pinned W3C SPARQL 1.2 RL test at its actual processing stage.

Select these cases with ``pytest -m w3c``. Ids are the keys the W3C report page uses,
such as ``syntax/test_1``. A test listed in ``w3c-expected-failures.json`` must fail:
when it starts passing, remove it from the ledger.
"""

from collections import Counter
from pathlib import Path

import pytest
import run_shacl_rules_tests as runner

ROOT = Path(__file__).parent / "shacl12-test-suite"
CASES = runner.collect_tests(ROOT, include_extensions=False)
ENGINE = runner.SHACLRulesTestRunner(ROOT)
EXPECTED_FAILURES = runner.load_expected_failures()


def case_param(case: runner.TestEntry) -> object:
    key = runner.wg_key(case.uri)
    known = EXPECTED_FAILURES.get(key)
    marks = [pytest.mark.w3c]
    if known:
        marks.append(pytest.mark.xfail(strict=True, reason=known["reason"]))
    return pytest.param(case, id=key, marks=marks)


def test_pinned_manifest() -> None:
    assert Counter(runner.wg_key(t.uri).split("/")[0] for t in CASES) == runner.BASELINE["entries"]
    assert len({t.uri for t in CASES}) == len(CASES)
    assert all(str(t.uri).startswith(runner.TEST_BASE) for t in CASES)


def test_ledger_names_only_pinned_tests() -> None:
    assert set(EXPECTED_FAILURES) <= {runner.wg_key(t.uri) for t in CASES}


@pytest.mark.parametrize("case", [case_param(c) for c in CASES])
def test_official(case: runner.TestEntry) -> None:
    result = ENGINE.run_test(case)
    assert result.outcome == runner.TestOutcome.PASSED, result.message
