"""An application-supplied offline resolver and explicit import denial."""

from rdflib import Graph

from srl import ImportPolicy, ImportResolutionError, RuleEngine, SRLParser

root = SRLParser().parse("IMPORTS <memory:library>")
documents = {"memory:library": "DATA { <urn:a> <urn:p> 42 }"}
engine = RuleEngine(root, import_loader=documents.__getitem__)
print(engine.query(Graph(), "{ ?s <urn:p> ?v }"))
try:
    RuleEngine(root, import_policy=ImportPolicy(enabled=False))
except ImportResolutionError as exc:
    print(exc)
