"""Exact inference and negative syntax expectations for every repository fixture."""

import json
from pathlib import Path
from uuid import UUID

import pytest
from rdflib import Literal, Namespace, URIRef

from srl import ParseError, RuleEngine, SRLParser, graphs_isomorphic, load_graph

ROOT = Path(__file__).parent / "test-cases"
EXPECTED = json.loads((ROOT / "expected.json").read_text(encoding="utf8"))
NEGATIVE = {f"path-expressions-{i:03d}" for i in (2, 4, 5, 6)}


@pytest.mark.parametrize("source", sorted(ROOT.rglob("*.srl")), ids=lambda p: p.stem)
def test_example_case(source: Path) -> None:
    if source.stem in NEGATIVE:
        with pytest.raises(ParseError):
            SRLParser().parse_file(source)
        return
    actual = RuleEngine(SRLParser().parse_file(source)).infer(
        load_graph(source.with_suffix(".ttl"))
    )
    if source.stem == "hash-functions-002":
        ns = Namespace("http://example.org/")
        assert {(s, p) for s, p, o in actual} == {
            (ns.order1, ns.transactionId),
            (ns.order2, ns.transactionId),
            (ns.user1, ns.sessionToken),
        }
        assert (
            len({UUID(str(o).removeprefix("urn:uuid:")) for _, _, o in actual}) == len(actual) == 3
        )
        for _, pred, o in actual:
            assert isinstance(o, Literal if pred == ns.sessionToken else URIRef)
        return
    expected = load_graph(data=EXPECTED[source.stem])
    assert graphs_isomorphic(actual, expected)
