"""Cross-check the other evaluation paths on every official expected graph."""

from pathlib import Path

import pytest
import run_shacl_rules_tests as runner

from srl import RuleEngine, SRLParser, graphs_isomorphic, load_graph

ROOT = Path(__file__).parent / "shacl12-test-suite"
CASES = [t for t in runner.collect_tests(ROOT, False) if t.test_type == runner.TestType.EVAL]


@pytest.mark.parametrize("case", CASES, ids=lambda t: t.name)
def test_evaluation_paths(case: runner.TestEntry) -> None:
    engine = RuleEngine(SRLParser().parse_file(Path.from_uri(str(case.action_ruleset))))
    data = load_graph(Path.from_uri(str(case.action_data)))
    original = set(data)
    expected = load_graph(Path.from_uri(str(case.result)))
    combined = engine.evaluate(data, inplace=False)
    assert graphs_isomorphic(combined - data, expected)
    traced, origins = engine.evaluate_with_provenance(data, inplace=False)
    assert graphs_isomorphic(traced - data, expected)
    assert {triple for triple, _, _ in origins} == set(traced) - original
    assert len(origins) == len(expected)
    assert set(data) == original
    assert engine.evaluate(data, inplace=True) is data
    assert graphs_isomorphic(data, combined)
