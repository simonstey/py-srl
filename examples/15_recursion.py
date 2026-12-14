"""Recursive construction of increasingly deep triple terms is unsafe."""

from srl import RuleEngine, SRLParser, StratificationError

rules = SRLParser().parse("PREFIX : <urn:ex:> RULE { ?s :p <<( ?s :p ?o )>> } WHERE { ?s :p ?o }")
try:
    RuleEngine(rules).stratify()
except StratificationError as exc:
    print(exc)
else:
    raise AssertionError("Expected a closed cycle")
