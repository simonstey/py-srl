"""Express transitive, symmetric and inverse relationships directly."""

from rdflib import Graph, Namespace

from srl import RuleEngine, SRLParser, serialize_graph

ex = Namespace("http://example.org/")
engine = RuleEngine(
    SRLParser().parse(
        """
PREFIX : <http://example.org/>
DATA { :a :ancestor :b . :b :ancestor :c . :a :friend :b }
RULE { ?x :ancestor ?z } WHERE { ?x :ancestor/:ancestor ?z }
RULE { ?x :friend ?y } WHERE { ?y :friend ?x }
RULE { ?x :descendant ?y } WHERE { ?y :ancestor ?x }
RULE { ?x :ancestor ?y } WHERE { ?y :descendant ?x }
"""
    )
)
result = engine.infer(Graph())
assert (ex.c, ex.descendant, ex.a) in result and (ex.b, ex.friend, ex.a) in result
print(serialize_graph(result))
