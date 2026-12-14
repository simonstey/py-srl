"""
SPARQL 1.2 RL - Engine module.

This module provides rule evaluation functionality including solution mappings,
expression evaluation, and fixpoint iteration.
"""

from .engine import ExtensionError, RuleEngine, evaluate_rules
from .expressions import EvaluationError, effective_boolean_value, eval_expr
from .rules import eval_rule
from .solutions import SolutionMapping, compatible, graphMatch, merge
from .stratification import (
    StratificationError,
    StratificationLayer,
    build_dependency_graph,
    possibly_matches,
    stratify,
    stratify_rules,
)

__all__ = [
    # Solution mappings
    "SolutionMapping",
    "compatible",
    "merge",
    "graphMatch",
    # Expression evaluation
    "eval_expr",
    "effective_boolean_value",
    "EvaluationError",
    # Rule evaluation
    "eval_rule",
    # Stratification
    "stratify",
    "stratify_rules",
    "StratificationLayer",
    "StratificationError",
    "build_dependency_graph",
    "possibly_matches",
    # Main engine
    "RuleEngine",
    "evaluate_rules",
    "ExtensionError",
]
