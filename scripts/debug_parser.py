"""Show a strict SPARQL-RL parse tree using the installed grammar."""

from srl import SRLParser

source = """PREFIX : <urn:example:>
RULE { :summary :count ?n } WHERE GROUND {
    GROUP { ?s :p ?o } [ ?n := COUNT(*) ]
}"""
if __name__ == "__main__":
    print(SRLParser().parser.parse(source, start="rule_set").pretty())
