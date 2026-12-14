"""Named and anonymous SPARQL-RL rules can share one document."""

from rdflib import Graph

from srl import RuleEngine, SRLParser

rules = SRLParser().parse(
    """
PREFIX : <http://example.org/>
DATA { :alice :age 40 . :bob :age 9 }
RULE :classify { ?p a :Person } WHERE { ?p :age ?years }
RULE { ?p a :Adult } WHERE { ?p a :Person ; :age ?years FILTER(?years >= 18) }
"""
)
rows = RuleEngine(rules).query(Graph(), "{ ?p a :Adult }")
assert [str(row["p"]) for row in rows] == ["http://example.org/alice"]
print(rows)
