"""Project RDF rule encoding, including the historical SHACL Rules vocabulary."""

from rdflib import Namespace

# Namespaces
SRLX = Namespace("https://simonstey.github.io/py-srl/ns/extensions#")
SRL = Namespace("http://www.w3.org/ns/shacl-rules#")
SPARQL = Namespace("http://www.w3.org/ns/sparql#")
SH = Namespace("http://www.w3.org/ns/shacl#")

# Classes
RuleSet = SRL.RuleSet
Rule = SRL.Rule
RuleElement = SRL.RuleElement
TriplePattern = SRL.TriplePattern
ConditionElement = SRL.ConditionElement
AssignmentElement = SRL.AssignmentElement
NegationElement = SRL.NegationElement

# Rule-set structure
rules = SRL.rules
data = SRL.data
head = SRL.head
body = SRL.body

# Triple positions
subject = SRL.subject
predicate = SRL.predicate
object_ = SRL.object  # ``object`` is a Python builtin; expose as object_

# Variables
varName = SRL.varName

# Rule elements
filter_ = SRL.filter  # ``filter`` is a Python builtin; expose as filter_
assign = SRL.assign
assignVar = SRL.assignVar
assignValue = SRL.assignValue
not_ = getattr(SRL, "not")  # srl:not

# Rule-to-shape targeting (opt-in extension; not part of the SRL spec)
targetShape = SRL.targetShape
focusVar = SRL.focusVar
rule = SRL.rule

__all__ = [
    "SRL",
    "SPARQL",
    "SH",
    "RuleSet",
    "Rule",
    "RuleElement",
    "TriplePattern",
    "ConditionElement",
    "AssignmentElement",
    "NegationElement",
    "rules",
    "data",
    "head",
    "body",
    "subject",
    "predicate",
    "object_",
    "varName",
    "filter_",
    "assign",
    "assignVar",
    "assignValue",
    "not_",
    "targetShape",
    "focusVar",
    "rule",
]
