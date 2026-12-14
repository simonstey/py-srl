"""SPARQL 1.2 RL section 6.7. The rules and data are from the pinned W3C draft."""

from pathlib import Path

from srl import RuleEngine, SRLParser, load_graph, serialize_graph

directory = Path(__file__).parent
engine = RuleEngine(SRLParser().parse_file(directory / "worked.srl"))
inferred = engine.infer(load_graph(directory / "worked.ttl"))
assert len(inferred) == 13
print(serialize_graph(inferred))
