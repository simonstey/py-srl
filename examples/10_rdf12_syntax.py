"""Extract directional text and annotated triple terms."""

from srl import RuleEngine, SRLParser, graphs_isomorphic, load_graph, serialize_graph

base = load_graph(data='PREFIX : <urn:ex:> :a :label "Hello"@en--ltr {| :score 8 |} .')
engine = RuleEngine(
    SRLParser().parse(
        """
PREFIX : <urn:ex:>
RULE { :report :fact <<( ?s :label ?name )>> ; :direction ?dir }
WHERE { ?s :label ?name {| :score ?score |} FILTER(?score > 5) SET(?dir := LANGDIR(?name)) }
"""
    )
)
result = engine.infer(base)
text = serialize_graph(result)
assert len(result) == 2 and graphs_isomorphic(result, load_graph(data=text))
print(text)
