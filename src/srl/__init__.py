"""
shacl-rules: Python SPARQL 1.2 RL (SRL) Parser and Evaluation Engine

A comprehensive implementation of the SPARQL 1.2 RL specification,
providing parsing, validation, and evaluation capabilities for RDF
rule-based reasoning.
"""

# Core AST
from .ast import (
    IRI,
    AggregateName,
    AggregationAssignment,
    AggregationFunction,
    Assignment,
    BlankNode,
    ConditionExpression,
    DataBlock,
    GroupElement,
    Literal,
    NegationElement,
    Prologue,
    Rule,
    RuleBody,
    RuleHead,
    RuleSet,
    TriplePattern,
    TripleTemplate,
    TripleTerm,
    Variable,
    WellFormednessError,
    validate_rule_set_well_formedness,
    validate_rule_well_formedness,
)

# Engine
from .engine import (
    EvaluationError,
    RuleEngine,
    SolutionMapping,
    StratificationError,
    evaluate_rules,
)
from .engine.imports import ImportPolicy, ImportResolutionError

# Parser
from .parser import ParseError, SRLParser
from .rdf.adapter import (
    DirectionalLiteral,
    RDFTripleTerm,
    graphs_isomorphic,
    load_graph,
    serialize_graph,
)

# Version handling with fallback
try:
    from srl._version import __version__
except ImportError:
    # Fallback for development installations without build
    try:
        from importlib.metadata import version

        __version__ = version("shacl-rules")
    except Exception:
        __version__ = "0.0.0+unknown"

__author__ = "Simon Steyskal"

__all__ = [
    "ImportPolicy",
    "ImportResolutionError",
    "SolutionMapping",
    "load_graph",
    "serialize_graph",
    "graphs_isomorphic",
    "RDFTripleTerm",
    "DirectionalLiteral",
    # Metadata
    "__version__",
    "__author__",
    # Parsing
    "SRLParser",
    # Engine
    "RuleEngine",
    "evaluate_rules",
    # AST - Core structures
    "RuleSet",
    "Rule",
    "RuleHead",
    "RuleBody",
    "Prologue",
    "DataBlock",
    # AST - RDF Terms
    "Variable",
    "IRI",
    "Literal",
    "BlankNode",
    # AST - Patterns
    "TriplePattern",
    "TripleTemplate",
    "ConditionExpression",
    "GroupElement",
    "AggregateName",
    "AggregationAssignment",
    "AggregationFunction",
    "NegationElement",
    "TripleTerm",
    "validate_rule_set_well_formedness",
    "Assignment",
    # Validation
    "validate_rule_well_formedness",
    # Exceptions
    "ParseError",
    "WellFormednessError",
    "StratificationError",
    "EvaluationError",
]
