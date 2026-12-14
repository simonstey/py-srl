"""Independent regressions for requirements outside the pinned manifests."""

import json
from contextlib import nullcontext
from itertools import product
from pathlib import Path
from unittest.mock import patch

import pytest
from click.testing import CliRunner
from rdflib import BNode, Graph, Literal, Namespace, URIRef
from rdflib.namespace import RDF

from srl import (
    DirectionalLiteral,
    EvaluationError,
    ImportPolicy,
    ImportResolutionError,
    ParseError,
    RDFTripleTerm,
    RuleEngine,
    SRLParser,
    StratificationError,
    WellFormednessError,
    graphs_isomorphic,
    load_graph,
    serialize_graph,
)
from srl.cli.main import cli
from srl.engine.expressions import _BUILTINS
from srl.engine.stratification import CLOSED, OPEN, build_dependency_graph, pattern_depends_on_rule
from srl.rdf import RDFSyntaxError, parse_rdf_rule_set, to_rdf_graph
from srl.rdf.vocab import SRLX

ROOT = Path(__file__).resolve().parents[1]
P = "PREFIX : <http://example/> PREFIX xsd: <http://www.w3.org/2001/XMLSchema#> "
EX = Namespace("http://example/")


def engine(src: str = "") -> RuleEngine:
    return RuleEngine(SRLParser().parse(P + src))


@pytest.mark.parametrize("ext,old", list(product((False, True), repeat=2)))
def test_modes(ext: bool, old: bool) -> None:
    with pytest.warns(DeprecationWarning) if old else nullcontext():
        parser = SRLParser(extensions=ext, legacy=old)
    parser.parse(P + "RULE {} WHERE GROUND { GROUP {} [] }")
    for text, enabled in [
        ("IF {} THEN {}", old),
        ("INVERSE(:p,:q)", old),
        ("TRANSITIVE(:p)", old),
        ("(:p) SYMMETRIC", old),
        ("RULE FOR ?x IN :S {} WHERE {}", ext),
        ("IF {} THEN :r FOR ?x IN :S {}", ext and old),
    ]:
        if enabled:
            parser.parse(P + text)
        else:
            with pytest.raises(ParseError):
                parser.parse(P + text)


def test_document_context() -> None:
    parser = SRLParser()
    doc = parser.parse(
        r'BASE <one/> BASE <../two/> PREFIX abc: <ns#> VERSION "1.2" RULE { <\u0073> abc:a\~ "\U0001F600\n" } WHERE {} VERSION "next"',
        source="https://example/path/r.srl",
    )
    template = doc.rules[0].head.templates[0]
    assert template.subject.value == "https://example/path/two/s"
    assert template.predicate.value == "https://example/path/two/ns#a~"
    assert template.object.value == "😀\n"
    assert doc.prologue.version == "next" and doc.rules[0].version == "1.2"
    for bad in ["abc:p", r'"\uD800"', r'"\U00110000"', '"x"@en--LTR']:
        with pytest.raises(ParseError):
            parser.parse(f"DATA {{ <s> <p> {bad} }}")
    assert len(parser.parse("# comment\rRULE {} WHERE {}").rules) == 1


@pytest.mark.parametrize(
    "body",
    [
        "NOT { ?s :p ?v } ?v :x ?z",
        "?s :p ?v GROUP BY ?s { ?s :x ?v } []",
        "GROUP { ?s :p ?v } [ ?s := COUNT(*) ]",
        "GROUP { ?s :p ?v } [ ?x := COUNT(*), ?x := MAX(?v) ]",
        "_:x :p ?v FILTER(true) ?s :q <<( _:x :z ?v )>>",
        "?s :p ?v ~_:tag SET(?n:=1) ?s :q ?v ~_:tag",
    ],
)
def test_local_scope(body: str) -> None:
    with pytest.raises(WellFormednessError):
        engine("RULE {} WHERE { " + body + " }")


def test_draft_example() -> None:
    rules = SRLParser().parse_file(ROOT / "examples/worked.srl")
    assert len(rules.rules) == 5
    edges = build_dependency_graph(rules.rules)
    assert (
        len(edges) == 6
        and list(edges.values()).count(OPEN) == 4
        and list(edges.values()).count(CLOSED) == 2
    )
    e = RuleEngine(rules)
    first, last = e.get_layers()
    assert (first.once, first.general, last.once, last.general) == ([], [0, 1, 2], [4], [3])
    data = load_graph(ROOT / "examples/worked.ttl")
    inferred = e.infer(data)
    assert len(inferred) == 13
    notes = set(inferred.subjects(RDF.type, EX.Notification))
    assert len(notes) == 3 and all(isinstance(n, BNode) for n in notes)
    assert {inferred.value(n, EX.concerns) for n in notes} == {EX.app, EX.frontend, EX.db}
    full, origins = e.evaluate_with_provenance(data, inplace=False)
    assert graphs_isomorphic(inferred, full - data) and len(origins) == 13


def test_dependencies_and_paths() -> None:
    assert build_dependency_graph([]) == {}
    rules = engine(
        """
    RULE { :a :q :b } WHERE {}
    RULE { ?a :r :b } WHERE { ?a :q ?a }
    RULE { :x :s :y } WHERE { ?a ^:q/:r ?b }
    RULE { :x :t :y } WHERE { _:a :q _:b }
    RULE { :x :u :y } WHERE { ?a ?p ?b }
    """
    ).rule_set.rules
    assert build_dependency_graph(rules) == {
        (i, j): OPEN
        for i, r in enumerate(rules)
        for j, h in enumerate(rules)
        for pattern in r.body.elements
        if pattern_depends_on_rule(pattern, h)
    }
    assert (1, 0) not in build_dependency_graph(rules)
    assert (2, 0) in build_dependency_graph(rules)
    assert (
        not engine("RULE { :x :p <<( :a :b :c )>> } WHERE { ?x :p ?o }")
        .rule_set.rules[0]
        .is_run_once()
    )
    with pytest.raises(StratificationError):
        engine(
            "RULE { ?s :q <<( ?s :p ?v )>> } WHERE { ?s :p ?v } RULE { ?s :p ?v } WHERE { ?s :q ?v }"
        ).stratify()


def test_ground_snapshot_and_inference() -> None:
    e = engine(
        """DATA { :a :p 1 . :b :p 2 }
    RULE { ?s :q ?n } WHERE GROUND { ?s :p ?n }
    RULE { ?s :added true } WHERE { ?s :p ?n NOT GROUND { ?s :p ?v } }
    RULE { :all :count ?n } WHERE GROUND { GROUP { ?s :p ?v } [ ?n := COUNT(*) ] }"""
    )
    base = load_graph(data=P + ":a :p 1 .")
    expected = load_graph(data=P + ":b :p 2 ; :added true . :a :q 1 . :all :count 1 .")
    assert graphs_isomorphic(e.infer(base), expected) and len(base) == 1
    original = set(base)
    result, prov = e.evaluate_with_provenance(base)
    assert result is base and set(base) - original == set(expected) == {t for t, _, _ in prov}
    assert sum(i == -1 for _, i, _ in prov) == 1
    assert RuleEngine(e.rule_set, max_iterations=2).infer(load_graph(data=P + ":a :p 1 ."))
    with pytest.raises(EvaluationError):
        RuleEngine(e.rule_set, max_iterations=1).infer(load_graph(data=P + ":a :p 1 ."))


def test_bags_and_queries() -> None:
    e = engine("DATA { :a :p :b,:c . :b :q :z . :c :q :z }")
    graph = Graph()
    assert [r.bindings for r in e.query(graph, "{ :a :p/:q ?v }")] == [{"v": EX.z}] * 2
    assert [r.bindings for r in e.query(graph, "{ _:x :q :z }")] == [{}, {}]
    assert [r.bindings for r in e.query(graph, "{}")] == [{}]
    assert not e.query(graph, "{ :a :missing ?v }")
    (row,) = e.query(
        graph,
        "{ GROUP { :a :p/:q ?v } [ ?a:=COUNT(*),?b:=COUNT(DISTINCT *) ] GROUP { SET(?a2:=3) } [ ?n:=SUM(?a2) ] }",
    )
    assert row.bindings == {"a": Literal(2), "b": Literal(1), "n": Literal(3)}
    assert e.query(graph, '{ GROUP { SET(?x := "no") } [ ?n:=SUM(?x) ] }') == []


def test_rdf12_and_unreferenced_link() -> None:
    d = ROOT / "tests/shacl12-test-suite/tests/sparql-rl/eval2"
    e = RuleEngine(SRLParser().parse_file(d / "link-2-path.srl"))
    # The unused result mentions x5, which is absent from link-2-data.ttl.
    # Check the entire difference as well as the four derivable connections.
    actual = e.infer(load_graph(d / "link-2-data.ttl"))
    expected = load_graph(d / "link-2-results.ttl")
    assert set(actual) == {
        (EX.x0, EX.connected, EX.x1),
        (EX.x0, EX.connected, EX.x2),
        (EX.x1, EX.connected, EX.x2),
        (EX.x3, EX.connected, EX.x4),
    }
    assert set(expected) - set(actual) == {
        (EX.x3, EX.connected, EX.x5),
        (EX.x4, EX.connected, EX.x5),
    }
    g = load_graph(data=P + '_:s :p <<( _:s :q <<( :a :r "Hello"@en--ltr )>> )>> .')
    assert graphs_isomorphic(g, load_graph(data=serialize_graph(g)))
    with pytest.raises(ValueError):
        serialize_graph(g, "xml")
    (row,) = engine().query(
        g, "{ ?s :p <<( ?s :q <<( :a :r ?name )>> )>> SET(?v:=LANGDIR(?name)) }"
    )
    assert isinstance(row["name"], DirectionalLiteral) and str(row["v"]) == "ltr"


def test_import_graph(tmp_path: Path) -> None:
    for name, content in {
        "a": "IMPORTS <b> IMPORTS <c>",
        "b": "IMPORTS <d>",
        "c": "IMPORTS <d>",
        "d": "IMPORTS <a>",
    }.items():
        (tmp_path / name).write_text(content + " DATA { _:same <urn:p> 1 }", encoding="utf8")
    root = SRLParser().parse_file(tmp_path / "a")
    assert len(RuleEngine(root).infer(Graph())) == 4
    with pytest.raises(ImportResolutionError):
        RuleEngine(root, resolve_imports=False)
    for uri in ["ftp://example.org/a", "https://example.org/a", "not-here"]:
        with pytest.raises(ImportResolutionError):
            engine(f"IMPORTS <{uri}>")
    doc = SRLParser().parse("IMPORTS <https://example.org/lib>")
    with patch("srl.engine.imports.urlopen") as fetch:
        response = fetch.return_value.__enter__.return_value
        response.geturl.return_value = "https://example.org/lib"
        response.read.return_value = b"DATA {}"
        assert RuleEngine(doc, import_policy=ImportPolicy(allow_network=True)).rule_set.is_resolved
        with pytest.raises(ImportResolutionError):
            RuleEngine(doc, import_policy=ImportPolicy(allow_network=True, max_bytes=2))


def test_codec_and_imported_gate() -> None:
    src = (
        P
        + """IMPORTS <urn:library> DATA {} DATA { :s :l "hey"@en--ltr }
    RULE :r FOR ?x IN :Shape { ?x :fact <<( ?x :count ?n )>> } WHERE GROUND {
        GROUP BY ?x { ?x ^:q/:p ?o SET(?z:=xsd:integer(?o)) } [ ?n:=COUNT(DISTINCT ?z) ]
        NOT GROUND { ?x :done true }
    }"""
    )
    rules = SRLParser(extensions=True).parse(src)
    encoded = to_rdf_graph(rules)
    with pytest.raises(RDFSyntaxError):
        parse_rdf_rule_set(encoded)
    restored = parse_rdf_rule_set(load_graph(data=serialize_graph(encoded)), extensions=True)
    assert restored.targeted_rules == rules.targeted_rules and restored.imports == rules.imports
    assert restored.data_blocks == rules.data_blocks
    shape = load_graph(
        data=P + "PREFIX sh: <http://www.w3.org/ns/shacl#> :Shape sh:targetClass :Person ."
    )
    e = RuleEngine(
        restored,
        extensions=True,
        shapes_graph=shape,
        import_loader=lambda _: P + "RULE { :x a :Person } WHERE {}",
    )
    g = load_graph(data=P + ":y :q :x ; :p 2 .")
    result, origins = e.evaluate_with_provenance(g, inplace=False)
    assert (EX.x, EX.fact, RDFTripleTerm(EX.x, EX["count"], Literal(1))) in result
    assert {i for _, i, _ in origins} == {-1, 0, 1}
    encoded.add((URIRef(EX.r), SRLX.ground, Literal(False)))
    with pytest.raises(RDFSyntaxError):
        parse_rdf_rule_set(encoded, extensions=True)


def test_context_and_errors() -> None:
    rows = engine().query(
        Graph(),
        """{
       SET(?a:=NOW()) SET(?b:=NOW()) SET(?x:=BNODE("a")) SET(?y:=BNODE("a"))
       SET(?z:=BNODE()) SET(?n:=1+2*3)
       FILTER(?a=?b && sameTerm(?x,?y) && !sameTerm(?y,?z))
       FILTER(IF(true,?n IN (1/0,7),1/0))
    }""",
    )
    assert len(rows) == 1 and rows[0]["n"] == Literal(7)
    assert not engine().query(Graph(), "{ FILTER(2 NOT IN (1/0,7)) }")
    assert engine("BASE <http://example/>").query(Graph(), '{ SET(?x:=IRI("a")) }')[0]["x"] == EX.a


def test_cli(tmp_path: Path) -> None:
    r = tmp_path / "rules.srl"
    d = tmp_path / "data.ttl"
    r.write_text(P + "RULE { ?x :derived ?v } WHERE { ?x :p ?v }")
    d.write_text(P + ':x :p "Hello"@en--ltr .')
    runner = CliRunner()
    for cmd in [["infer"], ["eval", "--results-only"]]:
        target = tmp_path / "out.ttl"
        result = runner.invoke(cli, [*cmd, str(r), str(d), "-o", str(target)])
        assert result.exit_code == 0, result.output
        assert graphs_isomorphic(
            load_graph(target), RuleEngine(SRLParser().parse_file(r)).infer(load_graph(d))
        )
    result = runner.invoke(cli, ["query", str(r), str(d), "--goal", "{ ?x :derived ?v }", "--json"])
    assert json.loads(result.output)["results"]["bindings"][0]["v"]["its:dir"] == "ltr"
    r.write_text(P + "RULE { ?x :p ?o } WHERE {}")
    assert runner.invoke(cli, ["parse", str(r)]).exit_code != 0


BUILTINS = {
    "STR": ":a",
    "LANG": '"a"@en',
    "LANGMATCHES": '"en","en"',
    "LANGDIR": '"a"@en--ltr',
    "DATATYPE": '"abc"',
    "IRI": '"urn:a"',
    "URI": '"urn:a"',
    "BNODE": "",
    "ABS": "-2",
    "ROUND": "1.5",
    "CEIL": "1.2",
    "FLOOR": "1.2",
    "CONCAT": '"a","b"',
    "SUBSTR": '"abc",1',
    "STRLEN": '"abc"',
    "REPLACE": '"abc","a","z"',
    "UCASE": '"a"',
    "LCASE": '"A"',
    "ENCODE_FOR_URI": '"a b"',
    "IF": "true,1,2",
    "STRLANG": '"a","en"',
    "STRLANGDIR": '"a","en","ltr"',
    "STRDT": '"1",xsd:integer',
    "SAMETERM": ":a,:a",
    "REGEX": '"abc","a"',
    "TRIPLE": ":a,:b,:c",
    "CONTAINS": '"abc","b"',
    "STRSTARTS": '"abc","b"',
    "STRENDS": '"abc","b"',
    "STRBEFORE": '"abc","b"',
    "STRAFTER": '"abc","b"',
    "YEAR": '"2026-01-01T12:34:56Z"^^xsd:dateTime',
    "MONTH": '"2026-01-01T12:34:56Z"^^xsd:dateTime',
    "DAY": '"2026-01-01T12:34:56Z"^^xsd:dateTime',
    "HOURS": '"2026-01-01T12:34:56Z"^^xsd:dateTime',
    "MINUTES": '"2026-01-01T12:34:56Z"^^xsd:dateTime',
    "SECONDS": '"2026-01-01T12:34:56Z"^^xsd:dateTime',
    "TIMEZONE": '"2026-01-01T12:34:56Z"^^xsd:dateTime',
    "TZ": '"2026-01-01T12:34:56Z"^^xsd:dateTime',
    "NOW": "",
    "UUID": "",
    "STRUUID": "",
    "ISIRI": ":a",
    "ISURI": ":a",
    "ISBLANK": ":a",
    "ISLITERAL": ":a",
    "ISNUMERIC": ":a",
    "HASLANG": ":a",
    "HASLANGDIR": ":a",
    "ISTRIPLE": "<<( :a :b :c )>>",
    "SUBJECT": "<<( :a :b :c )>>",
    "PREDICATE": "<<( :a :b :c )>>",
    "OBJECT": "<<( :a :b :c )>>",
}


@pytest.mark.parametrize("fn,arguments", BUILTINS.items())
def test_builtin(fn: str, arguments: str) -> None:
    assert set(BUILTINS) == _BUILTINS
    assert len(engine().query(Graph(), f"{{ SET(?result := {fn}({arguments})) }}")) == 1
    with pytest.raises(ParseError):
        SRLParser().parse(P + f"RULE {{}} WHERE {{ SET(?x:={fn}(1,2,3,4,5,)) }}")
    # Evaluation must propagate an error in an argument, including IF's test.
    # Zero-argument functions are evaluated before a failing outer operation.
    bad_args = "1/0" + ("," + arguments.split(",", 1)[1] if "," in arguments else "")
    failing = f"{fn}({bad_args})" if arguments or fn == "BNODE" else f"{fn}() / 0"
    assert engine().query(Graph(), f"{{ SET(?r := {failing}) }}") == []
    assert engine().query(Graph(), f"{{ FILTER({failing}) }}") == []
    assert engine().query(Graph(), f"{{ GROUP {{ SET(?r := {failing}) }} [ ?n := COUNT(*) ] }}")[0][
        "n"
    ] == Literal(0)
