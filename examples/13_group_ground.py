"""Compare the base graph with the graph after DATA and inference."""

from srl import RuleEngine, SRLParser, load_graph

base = load_graph(data="PREFIX : <urn:ex:> :a :cost 4 . :b :cost 5 .")
engine = RuleEngine(
    SRLParser().parse(
        """
PREFIX : <urn:ex:>
DATA { :c :cost 12 }
RULE { :bill :original ?total } WHERE GROUND {
    GROUP { ?x :cost ?price } [ ?total := SUM(?price) ]
}
RULE { ?x :added true } WHERE { ?x :cost ?n NOT GROUND { ?x :cost ?previous } }
"""
    )
)
assert str(engine.query(base, "{ :bill :original ?total }")[0]["total"]) == "9"
assert engine.query(base, "{ GROUP { ?x :missing ?y } [ ?min := MIN(?y) ] }") == []
print(
    engine.query(base, "{ ?x :added true GROUP { ?item :cost ?price } [ ?total := SUM(?price) ] }")
)
