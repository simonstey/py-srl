"""Serializer for the project RDF rule encoding, inverse of reader.py."""

import io
from collections.abc import Iterable
from typing import Optional

from rdflib import BNode, Graph
from rdflib import Literal as RDFLiteral
from rdflib import URIRef
from rdflib.collection import Collection
from rdflib.namespace import RDF
from rdflib.plugins.serializers.turtle import TurtleSerializer
from rdflib.term import Node

from ..ast import (
    Expression,
    GroupElement,
    InversePath,
    PathSequence,
    PropertyPath,
    RDFTerm,
    RuleBodyElement,
)
from ..ast.nodes import (
    IRI,
    Assignment,
    BinaryOp,
    BinaryOperator,
    BlankNode,
    BuiltInCall,
    ConditionExpression,
    DataBlock,
    FunctionCall,
    Literal,
    NegationElement,
    Rule,
    RuleSet,
    TargetedRule,
    TriplePattern,
    TripleTemplate,
    TripleTerm,
    UnaryOp,
    UnaryOperator,
    Variable,
)
from . import vocab as V
from .adapter import DirectionalLiteral, serialize_graph
from .vocab import SRLX as X

_CANONICAL_BINOP = {
    BinaryOperator.EQ: "equals",
    BinaryOperator.NE: "not-equals",
    BinaryOperator.LT: "less-than",
    BinaryOperator.GT: "greater-than",
    BinaryOperator.LE: "less-than-or-equal",
    BinaryOperator.GE: "greater-than-or-equal",
    BinaryOperator.AND: "logical-and",
    BinaryOperator.OR: "logical-or",
    BinaryOperator.ADD: "add",
    BinaryOperator.SUB: "subtract",
    BinaryOperator.MUL: "multiply",
    BinaryOperator.DIV: "divide",
}
_CANONICAL_UNOP = {
    UnaryOperator.NOT: "logical-not",
    UnaryOperator.MINUS: "unary-minus",
    UnaryOperator.PLUS: "unary-plus",
}


def _write_list(g: Graph, nodes: Iterable[Node]) -> Node:
    nodes = list(nodes)
    if not nodes:
        return RDF.nil
    head = BNode()
    Collection(g, head, list(nodes))
    return head


def _write_term(g: Graph, term: RDFTerm | PropertyPath) -> Node:
    if isinstance(term, InversePath):
        n = BNode()
        g.add((n, X.inverse, _write_term(g, term.path)))
        return n
    if isinstance(term, PathSequence):
        n = BNode()
        g.add((n, X.sequence, _write_list(g, [_write_term(g, p) for p in term.elements])))
        return n
    if isinstance(term, Variable):
        n = BNode()
        g.add((n, V.varName, RDFLiteral(term.name)))
        return n
    if isinstance(term, IRI):
        return URIRef(term.value)
    if isinstance(term, Literal):
        dt = URIRef(term.datatype.value) if term.datatype else None
        if term.direction:
            return DirectionalLiteral(term.value, term.language or "", term.direction)
        if term.language:
            return RDFLiteral(term.value, lang=term.language)
        return RDFLiteral(term.value, datatype=dt, normalize=False)
    if isinstance(term, BlankNode):
        return BNode(term.label) if term.label else BNode()
    if isinstance(term, TripleTerm):
        s = _write_term(g, term.subject)
        p = _write_term(g, term.predicate)
        o = _write_term(g, term.object)
        n = BNode()
        g.add((n, V.subject, s))
        g.add((n, V.predicate, p))
        g.add((n, V.object_, o))
        return n
    raise TypeError(f"Cannot write term: {term!r}")


def _write_expr(g: Graph, expr: Expression) -> Node:
    if isinstance(expr, (Variable, IRI, Literal, BlankNode, TripleTerm)):
        return _write_term(g, expr)
    if isinstance(expr, BinaryOp):
        n = BNode()
        pred = URIRef(str(V.SPARQL) + _CANONICAL_BINOP[expr.operator])
        g.add((n, pred, _write_list(g, [_write_expr(g, expr.left), _write_expr(g, expr.right)])))
        return n
    if isinstance(expr, UnaryOp):
        n = BNode()
        pred = URIRef(str(V.SPARQL) + _CANONICAL_UNOP[expr.operator])
        g.add((n, pred, _write_list(g, [_write_expr(g, expr.operand)])))
        return n
    if isinstance(expr, BuiltInCall):
        n = BNode()
        pred = URIRef(str(V.SPARQL) + expr.function_name)
        g.add((n, pred, _write_list(g, [_write_expr(g, a) for a in expr.arguments])))
        return n
    if isinstance(expr, FunctionCall):
        n = BNode()
        g.add(
            (
                n,
                URIRef(expr.function.value),
                _write_list(g, [_write_expr(g, a) for a in expr.arguments]),
            )
        )
        return n
    raise TypeError(f"Cannot write expression: {expr!r}")


def _write_triple(g: Graph, triple: TriplePattern | TripleTemplate) -> Node:
    n = BNode()
    g.add((n, V.subject, _write_term(g, triple.subject)))
    g.add((n, V.predicate, _write_term(g, triple.predicate)))
    g.add((n, V.object_, _write_term(g, triple.object)))
    return n


def _write_body_element(g: Graph, elt: RuleBodyElement) -> Node:
    if isinstance(elt, GroupElement):
        n = BNode()
        group = BNode()
        g.add((n, X.group, group))
        g.add((group, X["keys"], _write_list(g, [_write_term(g, k) for k in elt.keys])))
        g.add((group, X.pattern, _write_list(g, [_write_body_element(g, p) for p in elt.pattern])))
        assignments = []
        for a in elt.aggregations:
            item = BNode()
            assignments.append(item)
            g.add((item, X.variable, _write_term(g, a.variable)))
            g.add((item, X.function, X[a.function.name.value]))
            arg = a.function.argument
            g.add((item, X.argument, X.star if arg is None else _write_term(g, arg)))
            g.add((item, X.distinct, RDFLiteral(a.function.distinct)))
        g.add((group, X.aggregations, _write_list(g, assignments)))
        return n
    if isinstance(elt, TriplePattern):
        return _write_triple(g, elt)
    if isinstance(elt, ConditionExpression):
        n = BNode()
        g.add((n, V.filter_, _write_expr(g, elt.expression)))
        return n
    if isinstance(elt, Assignment):
        n = BNode()
        asg = BNode()
        g.add((asg, V.assignVar, _write_term(g, elt.variable)))
        g.add((asg, V.assignValue, _write_expr(g, elt.expression)))
        g.add((n, V.assign, asg))
        return n
    if isinstance(elt, NegationElement):
        n = BNode()
        if elt.evalground:
            g.add((n, X.ground, RDFLiteral(True)))
        members = [_write_body_element(g, e) for e in elt.body_patterns]
        g.add((n, V.not_, _write_list(g, members)))
        return n
    raise TypeError(f"Cannot write body element: {elt!r}")


def _write_rule(g: Graph, rule: Rule) -> Node:
    rn = URIRef(rule.iri.value) if rule.iri else BNode()
    if (rn, RDF.type, V.Rule) in g:
        raise ValueError(f"Duplicate RDF rule identifier {rn}")
    if rule.evalground:
        g.add((rn, X.ground, RDFLiteral(True)))
    if rule.base:
        g.add((rn, X.base, URIRef(rule.base.value)))
    g.add((rn, RDF.type, V.Rule))
    g.add((rn, V.body, _write_list(g, [_write_body_element(g, e) for e in rule.body.elements])))
    g.add((rn, V.head, _write_list(g, [_write_triple(g, t) for t in rule.head.templates])))
    return rn


def to_rdf_graph(rule_set: RuleSet) -> Graph:
    g = Graph()
    rs_node = BNode()
    g.add((rs_node, RDF.type, V.RuleSet))

    rule_nodes = [_write_rule(g, rule) for rule in rule_set.rules]

    for tr in rule_set.targeted_rules:
        rn = _write_rule(g, tr.rule)
        if tr.direction == "shape-to-rule":
            g.add((URIRef(tr.shape.value), V.rule, rn))
        else:
            g.add((rn, V.targetShape, URIRef(tr.shape.value)))
            rule_nodes.append(rn)
        g.add((rn, V.focusVar, RDFLiteral(tr.focus_var.name)))

    g.add((rs_node, V.rules, _write_list(g, rule_nodes)))

    if rule_set.imports:
        g.add((rs_node, X.imports, _write_list(g, [URIRef(i.value) for i in rule_set.imports])))
    if rule_set.declarations:
        raise ValueError("Legacy declarations have no RDF encoding")
    if len(rule_set.data_blocks) == 1:
        g.add(
            (
                rs_node,
                V.data,
                _write_list(g, [_write_triple(g, t) for t in rule_set.data_blocks[0].triples]),
            )
        )
    elif rule_set.data_blocks:
        blocks = [
            _write_list(g, [_write_triple(g, t) for t in block.triples])
            for block in rule_set.data_blocks
        ]
        g.add((rs_node, X.blocks, _write_list(g, blocks)))
    return g


def serialize(rule_set: RuleSet, fmt: str = "turtle") -> str:
    return serialize_graph(to_rdf_graph(rule_set), fmt)
