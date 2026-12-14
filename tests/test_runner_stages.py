"""Guards for the conformance gate, independent of upstream fixtures."""

from pathlib import Path
from unittest.mock import patch

import pytest
import run_shacl_rules_tests as runner
from rdflib import URIRef


@pytest.mark.parametrize(
    ("kind", "source", "stage"),
    [
        (runner.TestType.NEGATIVE_WELLFORMEDNESS, "RULE {", "syntax"),
        (runner.TestType.NEGATIVE_STRATIFICATION, "RULE {", "syntax"),
        (
            runner.TestType.NEGATIVE_STRATIFICATION,
            "RULE { ?x <urn:p> 1 } WHERE {}",
            "well-formedness",
        ),
        (runner.TestType.NEGATIVE_SYNTAX, "RULE {} WHERE {}", "syntax"),
    ],
)
def test_negative_requires_expected_failure(
    tmp_path: Path, kind: runner.TestType, source: str, stage: str
) -> None:
    path = tmp_path / "test.srl"
    path.write_text(source, encoding="utf8")
    test = runner.TestEntry(URIRef("urn:test"), "wrong stage", kind, URIRef(path.as_uri()))
    result = runner.SHACLRulesTestRunner(tmp_path).run_test(test)
    assert result.outcome == runner.TestOutcome.FAILED
    assert result.message and result.message.startswith(stage)


def test_unexpected_transformer_error_is_not_a_negative_pass(tmp_path: Path) -> None:
    path = tmp_path / "test.srl"
    path.write_text("RULE {} WHERE {}", encoding="utf8")
    test = runner.TestEntry(
        URIRef("urn:test"), "crash", runner.TestType.NEGATIVE_SYNTAX, URIRef(path.as_uri())
    )
    with patch(
        "srl.parser.transformer.SRLTransformer.rule_set",
        autospec=True,
        side_effect=RuntimeError("broken transformer"),
    ):
        result = runner.SHACLRulesTestRunner(tmp_path).run_test(test)
    assert result.outcome == runner.TestOutcome.FAILED
    assert "broken transformer" in str(result.message)


def test_reporting_counts_official_cases_only() -> None:
    suite = Path(__file__).parent / "shacl12-test-suite"
    entries = runner.collect_tests(suite, True)
    results = [runner.TestResult(case, runner.TestOutcome.PASSED) for case in entries]
    total = sum(runner.BASELINE["entries"].values())
    assert len(results) > total, "the targeting extension entries are part of this run"
    markdown = runner.MarkdownReportGenerator()
    markdown.add_results(results)
    assert markdown._counts() == (total, 0, 0)
    earl = runner.EARLReportGenerator()
    for result in results:
        earl.add_result(result)
    graph = earl.graph
    assert set(graph.objects(None, runner.EARL.test)) == {
        test.uri for test in entries if runner.official(test)
    }
    assert set(graph.objects(None, runner.EARL.subject)) == {earl.project_uri}
    assert set(graph.objects(None, runner.EARL.assertedBy)) == {earl.developer_uri}
