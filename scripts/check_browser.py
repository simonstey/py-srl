"""Run the same manifests against an srl-engine ES module and compare results."""

import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

from rdflib import URIRef
from rdflib.namespace import RDF, XSD
from rdflib.term import Node

from srl import RDFTripleTerm, RuleEngine, SRLParser, graphs_isomorphic, load_graph

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import run_shacl_rules_tests as runner


def read(uri: URIRef | None) -> str:
    return Path.from_uri(str(uri)).read_text(encoding="utf8") if uri else ""


def binding(term: Node) -> list[object]:
    if isinstance(term, RDFTripleTerm):
        return ["Quad", binding(term.subject), binding(term.predicate), binding(term.object)]
    if isinstance(term, URIRef):
        return ["NamedNode", str(term)]
    lang = getattr(term, "language", None) or ""
    datatype = getattr(term, "datatype", None) or (RDF.langString if lang else XSD.string)
    return ["Literal", str(term), str(datatype), lang, getattr(term, "direction", None) or ""]


def main() -> None:
    module = Path(
        sys.argv[1]
        if len(sys.argv) > 1
        else ROOT.parent / "shacl-rules/packages/srl-engine/dist/index.js"
    ).resolve()
    cases = runner.collect_tests(ROOT / "tests/shacl12-test-suite", False)
    total = sum(runner.BASELINE["entries"].values())
    assert len(cases) == total
    inputs = [
        dict(
            rules=read(t.action or t.action_ruleset),
            data=read(t.action_data),
            kind=t.test_type.value,
        )
        for t in cases
    ]
    if "--export" in sys.argv:
        meta = json.loads((ROOT / "tests/w3c-baseline.json").read_text(encoding="utf8"))
        vectors = [
            dict(case, uri=str(t.uri), result=read(t.result)) for t, case in zip(cases, inputs)
        ]
        payload = dict(
            upstream=meta["upstream"],
            revision=meta["revision"],
            license=meta["license"],
            cases=vectors,
        )
        target = ROOT.parent / "shacl-rules/packages/srl-engine/test/sparql-rl.json"
        target.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf8", newline="\n"
        )
        return
    goals = [
        ("DATA { :a :p 1,2 }", "{ GROUP { :a :p ?v } [ ?n := SUM(?v) ] }"),
        ("DATA { :a :p 1,2 } RULE { ?s :q ?v } WHERE { ?s :p ?v }", "{ ?s :q ?v }"),
        ("DATA { :a :p 1,2 }", "{ _:a :p ?v NOT GROUND { :a :p ?v } }"),
        ("DATA { :a :p :b,:c . :b :q :z . :c :q :z }", "{ :a :p/:q ?v }"),
        ("", "{}"),
        ("", "{ FILTER(2 NOT IN (1/0,7)) }"),
        ("", "{ FILTER(IF(true, 7 IN (1/0,7), 1/0)) }"),
        ("", "{ FILTER(1/0 || true) FILTER(!(1/0 && false)) }"),
        ("", "{ SET(?v:=IF(false,1/0,3)) }"),
        ("", "{ GROUP { SET(?x:=1/0) } [ ?n:=COUNT(*) ] }"),
        ("", '{ GROUP { SET(?x:="bad") } [ ?n:=SUM(?x) ] }'),
        ("", '{ FILTER(!sameTerm(BNODE(),BNODE())) FILTER(sameTerm(BNODE("a"),BNODE("a"))) }'),
        ("BASE <http://example/base/>", '{ SET(?v:=IRI("child")) }'),
        ('DATA { :a :label "text"@en--ltr }', "{ ?s :label ?text SET(?d:=LANGDIR(?text)) }"),
        ("DATA { :a :p <<( :s :p :o )>> }", "{ ?s :p ?t SET(?o:=OBJECT(?t)) }"),
        ("DATA { :a :p 1,2 . :b :p 4 }", "{ GROUP BY ?s { ?s :p ?n } [ ?v:=SUM(?n) ] }"),
        ("DATA { :a :p 1 }", "{ :a :p ?v NOT { :a :p ?v } }"),
    ]
    prefix = "PREFIX : <http://example/> "
    inputs.extend(dict(rules=prefix + r, goal=q, kind="query", data="") for r, q in goals)
    result = subprocess.run(
        ["node", str(ROOT / "scripts/check-browser.mjs"), module.as_uri()],
        input=json.dumps(inputs),
        capture_output=True,
        encoding="utf8",
    )
    if result.returncode:
        sys.exit(result.stderr)
    outputs = json.loads(result.stdout)
    assert len(outputs) == len(inputs)
    passed = Counter()
    failed = []
    for t, out in zip(cases, outputs):
        reason = out.get("error", "")
        stage = out["stage"]
        kind = t.test_type
        expected = {
            runner.TestType.NEGATIVE_SYNTAX: "syntax",
            runner.TestType.NEGATIVE_WELLFORMEDNESS: "wellformed",
            runner.TestType.NEGATIVE_STRATIFICATION: "stratification",
        }.get(kind, "passed")
        if stage == expected:
            if kind != runner.TestType.EVAL or graphs_isomorphic(
                load_graph(data=out["result"]), load_graph(Path.from_uri(str(t.result)))
            ):
                passed[str(t.uri).rsplit("/", 2)[-2]] += 1
                continue
            reason = "Graph mismatch " + out["result"][:150]
        failed.append(f"{t.name} {stage} (expected {expected}) {reason[:160]}")
    print(dict(passed), sum(passed.values()), "/", total)
    for item in failed:
        print(item.replace("\n", " "))
    for (rules, goal), out in zip(goals, outputs[len(cases) :]):
        rows = RuleEngine(SRLParser().parse(prefix + rules)).query(load_graph(data=""), goal)
        bindings = [{k: binding(v) for k, v in row.bindings.items()} for row in rows]

        def canonical(items: list[dict[str, object]]) -> list[str]:
            return sorted(json.dumps(row, sort_keys=True) for row in items)

        if out["stage"] != "passed" or canonical(bindings) != canonical(out.get("bindings", [])):
            print("Query mismatch", goal, out, "expected", bindings)
            failed.append(goal)
    if failed:
        sys.exit(1)
    print(f"All {len(goals)} shared query checks passed.")


if __name__ == "__main__":
    main()
