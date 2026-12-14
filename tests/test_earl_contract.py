"""The EARL report must satisfy what the W3C report page reads from it.

``wg_view`` is a Python port of the reading rules in
``shacl12-test-suite/reports-srl.js`` of w3c/data-shapes: assertions are keyed by their
test IRI, each contributes an outcome and a date, and the test subject contributes a
name, a homepage and a description. Results for tests outside the suite are reported
there as unknown tests, so the report must name exactly the pinned entries.
"""

import json
import re
from pathlib import Path

import pytest
import run_shacl_rules_tests as runner
from rdflib import Graph, URIRef
from rdflib.namespace import DCTERMS, FOAF, RDF

from srl import __version__, load_graph

DOAP, EARL = runner.DOAP, runner.EARL
PASSED, FAILED = runner.TestOutcome.PASSED, runner.TestOutcome.FAILED
SUITE = Path(__file__).parent / "shacl12-test-suite"
CASES = runner.collect_tests(SUITE, include_extensions=True)
OFFICIAL = [case for case in CASES if runner.official(case)]
KEYS = [runner.wg_key(case.uri) for case in OFFICIAL]
COMMITTED = runner.REPO_ROOT / "report.ttl"
REPORT = URIRef(runner.REPORT_IRI)
OUTCOMES = {"passed", "failed", "cantTell", "inapplicable", "untested"}
STAMP = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")


def results(failing: dict[str, str] | None = None) -> list[runner.TestResult]:
    """One result per pinned entry, extensions included. ``failing`` maps keys to messages."""
    failing = failing or {}
    return [
        runner.TestResult(
            case,
            FAILED if runner.wg_key(case.uri) in failing else PASSED,
            failing.get(runner.wg_key(case.uri)),
        )
        for case in CASES
    ]


def report(outcomes: list[runner.TestResult], **options: object) -> runner.EARLReportGenerator:
    earl = runner.EARLReportGenerator(**options)  # type: ignore[arg-type]
    for result in outcomes:
        earl.add_result(result)
    return earl


def wg_view(graph: Graph) -> dict[URIRef, dict[str, object]]:
    """What the W3C report page extracts from a report, per implementation."""
    implementations: dict[URIRef, dict[str, object]] = {}
    for assertion, test in graph.subject_objects(EARL.test):
        subject = graph.value(assertion, EARL.subject)
        result = graph.value(assertion, EARL.result)
        assert subject is not None and result is not None, f"incomplete assertion for {test}"
        outcome = graph.value(result, EARL.outcome)
        date = graph.value(result, DCTERMS.date)
        assert outcome is not None and date is not None, f"incomplete result for {test}"
        entry = implementations.setdefault(
            subject,
            dict(
                name=graph.value(subject, DOAP.name),
                homepage=graph.value(subject, DOAP.homepage),
                description=graph.value(subject, DOAP.description),
                outcomes={},
                dates=set(),
            ),
        )
        key = runner.wg_key(test)
        assert key not in entry["outcomes"], f"two results for {key}"  # type: ignore[operator]
        entry["outcomes"][key] = str(outcome).removeprefix(str(EARL))  # type: ignore[index]
        entry["dates"].add(str(date))  # type: ignore[attr-defined]
    return implementations


def assert_wg_contract(graph: Graph, version: str | None = None) -> dict[str, str]:
    """Check one parsed report and return its outcome per test key."""
    view = wg_view(graph)
    assert len(view) == 1, "one implementation per report"
    ((subject, entry),) = view.items()
    assert str(entry["name"]) == "shacl-rules (py-srl)"
    assert entry["homepage"] is not None and entry["description"] is not None
    assert {DOAP.Project, EARL.TestSubject, EARL.Software} <= set(graph.objects(subject, RDF.type))

    outcomes: dict[str, str] = entry["outcomes"]  # type: ignore[assignment]
    assert sorted(outcomes) == sorted(KEYS), "exactly the pinned official entries, no unknown tests"
    assert set(outcomes.values()) <= OUTCOMES
    dates: set[str] = entry["dates"]  # type: ignore[assignment]
    assert len(dates) == 1, "one timestamp per run"

    assert graph.value(REPORT, FOAF.primaryTopic) == subject
    assert str(graph.value(REPORT, DCTERMS.issued)) in dates
    assert graph.value(REPORT, DCTERMS.source) is not None
    developer = graph.value(REPORT, FOAF.maker)
    assert {FOAF.Person, EARL.Assertor} <= set(graph.objects(developer, RDF.type))
    assert set(graph.objects(None, EARL.assertedBy)) == {developer}
    assert set(graph.objects(None, EARL.mode)) == {EARL.automatic}
    assert graph.value(subject, DOAP.developer) == developer
    assert graph.value(subject, DOAP.license) is not None

    release = graph.value(subject, DOAP.release)
    assert graph.value(release, DOAP.name) is not None
    if version:
        assert str(graph.value(release, DOAP.revision)) == version
        assert version in str(entry["description"])
    return outcomes


def assert_utc_stamps(turtle: str) -> None:
    """Every date in the file is the same second-precision UTC timestamp."""
    stamps = set(re.findall(r'dct:(?:date|issued) "([^"]+)"\^\^xsd:dateTime', turtle))
    assert len(stamps) == 1 and STAMP.fullmatch(next(iter(stamps))), stamps


def test_generated_report_meets_the_wg_contract(tmp_path: Path) -> None:
    path = tmp_path / "shacl-rules-sparql-rl-earl.ttl"
    report(results()).serialize(path)
    assert b"\r" not in path.read_bytes()
    assert_utc_stamps(path.read_text(encoding="utf8"))
    by_rdflib = Graph().parse(path, format="turtle", publicID=runner.REPORT_IRI)
    outcomes = assert_wg_contract(by_rdflib, __version__)
    assert set(outcomes.values()) == {"passed"}
    # A second, independent Turtle parser must read the same graph.
    assert len(load_graph(path)) == len(by_rdflib)
    assert str(by_rdflib.value(REPORT, DCTERMS.source)) == runner.suite_url(runner.REVISION)


def test_assertions_follow_manifest_order() -> None:
    listed = re.findall(r"earl:test <([^>]+)>", report(results()).turtle())
    assert listed == [str(case.uri) for case in OFFICIAL]


def test_report_is_reproducible(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "1797267600")
    first, second = report(results()).turtle(), report(results()).turtle()
    assert first == second
    assert '"2026-12-14T17:00:00Z"^^xsd:dateTime' in first
    assert '"2026-12-14"^^xsd:date' in first


def test_failures_are_recorded_as_failed_with_their_message() -> None:
    message = 'syntax: unexpected "token"\n  at line 2 \\ column 4'
    graph = report(results({KEYS[0]: message})).graph
    outcomes = assert_wg_contract(graph)
    assert outcomes[KEYS[0]] == "failed"
    assert list(outcomes.values()).count("failed") == 1
    assert [str(info) for info in graph.objects(None, EARL.info)] == [message]


def test_messages_do_not_embed_the_checkout_path() -> None:
    local = runner.REPO_ROOT / "tests" / "case.srl"
    for spelling in (str(local), local.as_posix(), local.as_uri()):
        cleaned = runner.portable(f"syntax: cannot read {spelling}")
        assert str(runner.REPO_ROOT) not in cleaned and runner.REPO_ROOT.as_posix() not in cleaned
        assert cleaned.endswith("case.srl")


def test_gate_passes_only_when_failures_match_the_ledger() -> None:
    known = {KEYS[0]: {"reason": "not implemented"}}
    assert runner.gate(results(), {}) == []
    assert runner.gate(results({KEYS[0]: "boom"}), known) == []
    assert runner.gate(results({KEYS[0]: "boom"}), {}) == [f"unexpected failure: {KEYS[0]}"]
    (problem,) = runner.gate(results(), known)
    assert problem.startswith(f"unexpected pass: {KEYS[0]}")


def test_gate_flags_stale_ledger_entries_and_extension_failures() -> None:
    stale = {"syntax/no-such-test": {"reason": "removed upstream"}}
    (problem,) = runner.gate(results(), stale)
    assert problem.startswith("stale entry: syntax/no-such-test")
    assert runner.gate(results(), stale, complete=False) == []

    extension = next(case for case in CASES if not runner.official(case))
    outcomes = [runner.TestResult(case, FAILED if case is extension else PASSED) for case in CASES]
    assert runner.gate(outcomes, {}) == [f"failed outside the official suite: {extension.name}"]


def test_ledger_entries_need_a_reason(tmp_path: Path) -> None:
    ledger = tmp_path / "ledger.json"
    ledger.write_text(json.dumps({KEYS[0]: {"issue": "https://example.org/1"}}), encoding="utf8")
    with pytest.raises(ValueError, match="needs a reason"):
        runner.load_expected_failures(ledger)
    ledger.write_text(json.dumps({KEYS[0]: {"reason": "not implemented"}}), encoding="utf8")
    assert runner.load_expected_failures(ledger) == {KEYS[0]: {"reason": "not implemented"}}


def test_check_report_detects_stale_outcomes_and_a_moved_pin(tmp_path: Path) -> None:
    path = tmp_path / "report.ttl"
    report(results()).serialize(path)
    assert runner.check_report(path, results(), runner.REVISION) == []
    (stale,) = runner.check_report(path, results({KEYS[3]: "boom"}), runner.REVISION)
    assert KEYS[3] in stale and "report says passed" in stale and "run says failed" in stale
    (moved,) = runner.check_report(path, results(), "0" * 40)
    assert "records suite" in moved


@pytest.mark.skipif(not COMMITTED.exists(), reason="the root report is not part of the sdist")
def test_committed_report_is_current() -> None:
    """The report in the repository must meet the contract and state today's outcomes.

    The expected outcome of each entry comes from the ledger. ``test_w3c_conformance``
    proves that the ledger matches what the engine does.
    """
    assert_utc_stamps(COMMITTED.read_text(encoding="utf8"))
    graph = Graph().parse(COMMITTED, format="turtle", publicID=runner.REPORT_IRI)
    outcomes = assert_wg_contract(graph)
    ledger = runner.load_expected_failures()
    assert outcomes == {key: "failed" if key in ledger else "passed" for key in KEYS}
    assert str(graph.value(REPORT, DCTERMS.source)) == runner.suite_url(runner.REVISION)
