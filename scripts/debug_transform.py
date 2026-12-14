"""Inspect the AST and validate a SPARQL-RL document."""

from srl import RuleEngine, SRLParser

if __name__ == "__main__":
    doc = SRLParser().parse(
        """
        PREFIX : <urn:example:>
        RULE { ?person :isParent true } WHERE {
            ?person a :Person . ?person :parentOf ?child
            NOT GROUND { ?person :isParent true }
        }
    """
    )
    print(repr(doc))
    print(RuleEngine(doc).get_layers())
