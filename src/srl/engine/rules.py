"""Left-to-right evaluation over the active graph and the base snapshot."""

from collections.abc import Iterable

from rdflib import Graph

from ..ast import (
    Assignment,
    ConditionExpression,
    GroupElement,
    NegationElement,
    Rule,
    RuleBodyElement,
    TriplePattern,
)
from .aggregation import group
from .expressions import ExpressionContext, effective_boolean_value, eval_expr
from .solutions import SolutionMapping, extend, graphMatch, join


def eval_rule(
    rule: Rule,
    graph: Graph,
    active_graph: Graph | None = None,
    seed: SolutionMapping | None = None,
    *,
    base: Graph | None = None,
    context: ExpressionContext | None = None,
) -> list[SolutionMapping]:
    original = graph if base is None else base
    target = graph if active_graph is None else active_graph
    ctx = context or ExpressionContext()
    ctx.base = rule.base.value if rule.base else None

    def sequence(
        elements: Iterable[RuleBodyElement], initial: SolutionMapping, g: Graph
    ) -> list[SolutionMapping]:
        rows = [initial]
        for element in elements:
            if not rows:
                break
            if isinstance(element, TriplePattern):
                rows = join(rows, graphMatch(g, element))
            elif isinstance(element, ConditionExpression):
                rows = [
                    mu
                    for mu in rows
                    if effective_boolean_value(eval_expr(element.expression, mu, g, context=ctx))
                ]
            elif isinstance(element, Assignment):
                rows = [
                    extend(mu, element.variable, value)
                    for mu in rows
                    if (value := eval_expr(element.expression, mu, g, context=ctx)) is not None
                ]
            elif isinstance(element, NegationElement):
                inner = original if element.evalground else g
                rows = [mu for mu in rows if not sequence(element.body_patterns, mu, inner)]
            elif isinstance(element, GroupElement):
                rows = group(element, rows, lambda mu: sequence(element.pattern, mu, g))
        return rows

    return sequence(
        rule.body.elements, seed or SolutionMapping(), original if rule.evalground else target
    )
