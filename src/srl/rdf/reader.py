"""
Reader for py-srl's project-specific RDF rule encoding.

Parses an RDF graph encoding a ``srl:RuleSet`` into the AST defined in
srl.ast.nodes. The RDF encoding uses:

  * ``srl:RuleSet`` with ``srl:rules`` (list) and ``srl:data`` (list);
  * each rule has ``srl:body`` (list of rule elements) and ``srl:head`` (list
    of triple templates);
  * a triple pattern/template element has ``srl:subject``/``srl:predicate``/
    ``srl:object``, where a variable is a node ``[ srl:varName "x" ]``;
  * ``srl:filter`` holds a filter expression (a ``sparql:*`` function term);
  * ``srl:assign`` holds ``srl:assignVar`` and ``srl:assignValue``;
  * ``srl:not`` holds a list of negation-body rule elements.

The SPARQL function vocabulary (``sparql:less-than`` etc.) maps to the AST's
BinaryOp / BuiltInCall nodes.
"""

from typing import List, Optional

from rdflib import BNode, Graph
from rdflib import Literal as RDFLiteral
from rdflib import URIRef
from rdflib.collection import Collection

from ..ast.nodes import (
    IRI,
    Assignment,
    BinaryOp,
    BinaryOperator,
    BlankNode,
    BuiltInCall,
    ConditionExpression,
    DataBlock,
    Literal,
    NegationElement,
    Prologue,
    Rule,
    RuleBody,
    RuleHead,
    RuleSet,
    TargetedRule,
    TriplePattern,
    TripleTemplate,
    UnaryOp,
    UnaryOperator,
    Variable,
)
from . import vocab as V


class RDFSyntaxError(Exception):
    """Raised when an RDF graph is not a well-formed SRL/RDF rule set."""


# SPARQL function IRI -> BinaryOperator (for relational/arithmetic ops).
# The spec's RDF examples use sparql:equals, sparql:logical-or, sparql:logical-and,
# sparql:less-than, sparql:greater-than. Accept both those canonical names and
# common aliases.
_SPARQL_BINOP = {
    str(V.SPARQL["less-than"]): BinaryOperator.LT,
    str(V.SPARQL["greater-than"]): BinaryOperator.GT,
    str(V.SPARQL["less-than-or-equal"]): BinaryOperator.LE,
    str(V.SPARQL["greater-than-or-equal"]): BinaryOperator.GE,
    str(V.SPARQL["equals"]): BinaryOperator.EQ,
    str(V.SPARQL["equal"]): BinaryOperator.EQ,
    str(V.SPARQL["not-equals"]): BinaryOperator.NE,
    str(V.SPARQL["not-equal"]): BinaryOperator.NE,
    str(V.SPARQL["logical-and"]): BinaryOperator.AND,
    str(V.SPARQL["and"]): BinaryOperator.AND,
    str(V.SPARQL["logical-or"]): BinaryOperator.OR,
    str(V.SPARQL["or"]): BinaryOperator.OR,
    str(V.SPARQL["add"]): BinaryOperator.ADD,
    str(V.SPARQL["subtract"]): BinaryOperator.SUB,
    str(V.SPARQL["multiply"]): BinaryOperator.MUL,
    str(V.SPARQL["divide"]): BinaryOperator.DIV,
}


# SPARQL function IRI -> UnaryOperator (for unary logical/arithmetic ops).
_SPARQL_UNOP = {
    str(V.SPARQL["logical-not"]): UnaryOperator.NOT,
    str(V.SPARQL["unary-minus"]): UnaryOperator.MINUS,
    str(V.SPARQL["unary-plus"]): UnaryOperator.PLUS,
}


from pathlib import Path

from rdflib.namespace import RDF
from rdflib.term import Node

from ..ast import (
    AggregateName,
    AggregationAssignment,
    AggregationFunction,
    Expression,
    FunctionCall,
    GroupElement,
    InversePath,
    PathSequence,
    PropertyPath,
    RDFTerm,
    RuleBodyElement,
    TripleTerm,
)
from ..ast.nodes import _variables_in_pattern
from .adapter import DirectionalLiteral, load_graph
from .vocab import SRLX as X


def _optional(g: Graph, s: Node, p: URIRef) -> Node | None:
    values = list(g.objects(s, p))
    if len(values) > 1:
        raise RDFSyntaxError(f"Multiple values of {p} on {s}")
    return values[0] if values else None


def _one(g: Graph, s: Node, p: URIRef) -> Node:
    value = _optional(g, s, p)
    if value is None:
        raise RDFSyntaxError(f"Missing {p} on {s}")
    return value


def _bool(g: Graph, s: Node, p: URIRef) -> bool:
    value = _optional(g, s, p)
    if value is None:
        return False
    if isinstance(value, RDFLiteral) and isinstance(value.value, bool):
        return value.value
    raise RDFSyntaxError(f"Invalid boolean {value}")


def _rdf_list(g: Graph, node: Node | None) -> list[Node]:
    result = []
    seen: set[Node] = set()
    while node is not None and node != RDF.nil:
        if node in seen:
            raise RDFSyntaxError("Cycle in RDF list")
        seen.add(node)
        result.append(_one(g, node, RDF.first))
        node = _one(g, node, RDF.rest)
    return result


def _iri(n: Node) -> IRI:
    if not isinstance(n, URIRef):
        raise RDFSyntaxError(f"Expected an IRI, got {n}")
    return IRI(str(n))


def _variable(g: Graph, node: Node) -> Variable:
    name = _one(g, node, V.varName)
    if not isinstance(name, RDFLiteral) or not str(name):
        raise RDFSyntaxError("Invalid variable name")
    return Variable(str(name))


def _term_to_ast(g: Graph, node: Node) -> RDFTerm:
    if isinstance(node, DirectionalLiteral):
        return Literal(node.value, node.language, direction=node.direction)
    if isinstance(node, RDFLiteral):
        return Literal(str(node), node.language, IRI(str(node.datatype)) if node.datatype else None)
    if (node, V.varName, None) in g:
        return _variable(g, node)
    if isinstance(node, URIRef):
        return IRI(str(node))
    if isinstance(node, BNode):
        if any((node, p, None) in g for p in (V.subject, V.predicate, V.object_)):
            t = _head_template(g, node)
            return TripleTerm(t.subject, t.predicate, t.object)
        if any(g.predicate_objects(node)):
            raise RDFSyntaxError(f"Invalid blank-node term {node}")
        return BlankNode(str(node))
    raise RDFSyntaxError(f"Unknown RDF term {node}")


def _expr_to_ast(g: Graph, node: Node) -> Expression:
    if isinstance(node, BNode):
        calls = [(str(p), o) for p, o in g.predicate_objects(node) if p != RDF.type]
        if len(calls) == 1 and calls[0][0] != str(V.varName):
            name, args_node = calls[0]
            args = [_expr_to_ast(g, n) for n in _rdf_list(g, args_node)]
            if name in _SPARQL_UNOP and len(args) == 1:
                return UnaryOp(_SPARQL_UNOP[name], args[0])
            if name in _SPARQL_BINOP and len(args) == 2:
                return BinaryOp(_SPARQL_BINOP[name], args[0], args[1])
            if name in _SPARQL_BINOP or name in _SPARQL_UNOP:
                raise RDFSyntaxError(f"Incorrect arity for {name}")
            if name.startswith(str(V.SPARQL)):
                return BuiltInCall(name.removeprefix(str(V.SPARQL)), args)
            return FunctionCall(IRI(name), args)
    return _term_to_ast(g, node)


def _path(g: Graph, node: Node) -> PropertyPath:
    inv = _optional(g, node, X.inverse)
    seq = _optional(g, node, X.sequence)
    if inv is not None and seq is not None:
        raise RDFSyntaxError("Ambiguous property path")
    if inv is not None:
        return InversePath(_path(g, inv))
    if seq is not None:
        parts = [_path(g, n) for n in _rdf_list(g, seq)]
        if not parts:
            raise RDFSyntaxError("Empty path")
        return PathSequence(parts)
    return _iri(node)


def _head_template(g: Graph, node: Node) -> TripleTemplate:
    pred = _term_to_ast(g, _one(g, node, V.predicate))
    if not isinstance(pred, (IRI, Variable)):
        raise RDFSyntaxError("Invalid predicate")
    return TripleTemplate(
        _term_to_ast(g, _one(g, node, V.subject)), pred, _term_to_ast(g, _one(g, node, V.object_))
    )


def _body_element(g: Graph, node: Node) -> RuleBodyElement:
    choices = [p for p in (V.filter_, V.assign, V.not_, V.subject, X.group) if (node, p, None) in g]
    if len(choices) != 1:
        raise RDFSyntaxError(f"Unknown or ambiguous rule element {node}")
    kind = choices[0]
    value = _one(g, node, kind)
    if kind == V.filter_:
        return ConditionExpression(_expr_to_ast(g, value))
    if kind == V.assign:
        return Assignment(
            _variable(g, _one(g, value, V.assignVar)),
            _expr_to_ast(g, _one(g, value, V.assignValue)),
        )
    if kind == V.not_:
        patterns: list[TriplePattern | ConditionExpression] = []
        for part in _rdf_list(g, value):
            element = _body_element(g, part)
            if not isinstance(element, (TriplePattern, ConditionExpression)):
                raise RDFSyntaxError("Invalid negation pattern")
            patterns.append(element)
        return NegationElement(patterns, _bool(g, node, X.ground))
    if kind == X.group:
        keys = tuple(_variable(g, k) for k in _rdf_list(g, _one(g, value, X["keys"])))
        inner: list[TriplePattern | ConditionExpression | Assignment] = []
        for part in _rdf_list(g, _one(g, value, X.pattern)):
            element = _body_element(g, part)
            if not isinstance(element, (TriplePattern, ConditionExpression, Assignment)):
                raise RDFSyntaxError("Invalid group pattern")
            inner.append(element)
        aggs = []
        for item in _rdf_list(g, _one(g, value, X.aggregations)):
            var = _variable(g, _one(g, item, X.variable))
            arg = _one(g, item, X.argument)
            try:
                fn = AggregateName(str(_one(g, item, X.function)).removeprefix(str(X)))
                func = AggregationFunction(
                    fn, None if arg == X.star else _variable(g, arg), _bool(g, item, X.distinct)
                )
            except ValueError as exc:
                raise RDFSyntaxError(str(exc)) from exc
            aggs.append(AggregationAssignment(var, func))
        return GroupElement(keys, tuple(inner), tuple(aggs))
    pred = _one(g, node, V.predicate)
    path = _variable(g, pred) if (pred, V.varName, None) in g else _path(g, pred)
    return TriplePattern(_term_to_ast(g, value), path, _term_to_ast(g, _one(g, node, V.object_)))


def _build_rule(g: Graph, node: Node) -> Rule:
    body = RuleBody([_body_element(g, n) for n in _rdf_list(g, _one(g, node, V.body))])
    head = RuleHead([_head_template(g, n) for n in _rdf_list(g, _one(g, node, V.head))])
    base = _optional(g, node, X.base)
    return Rule(
        head,
        body,
        _iri(node) if isinstance(node, URIRef) else None,
        evalground=_bool(g, node, X.ground),
        base=_iri(base) if base else None,
    )


def parse_rdf_rule_set(graph: Graph, extensions: bool = False) -> RuleSet:
    roots = list(graph.subjects(RDF.type, V.RuleSet))
    if len(roots) != 1:
        raise RDFSyntaxError("Expected exactly one srl:RuleSet")
    root = roots[0]
    imports = [_iri(i) for i in _rdf_list(graph, _optional(graph, root, X.imports))]
    rs = RuleSet(Prologue(imports=imports), [], [], extensions=extensions)

    def add_target(n: Node, shape: Node, direction: str) -> None:
        if not extensions:
            raise RDFSyntaxError("Targeted rules require extensions=True")
        focus = _optional(graph, n, V.focusVar)
        rs.targeted_rules.append(
            TargetedRule(
                _build_rule(graph, n), Variable(str(focus or "this")), _iri(shape), direction
            )
        )

    for node in _rdf_list(graph, _optional(graph, root, V.rules)):
        target = _optional(graph, node, V.targetShape)
        if target is None:
            rs.rules.append(_build_rule(graph, node))
        else:
            add_target(node, target, "rule-to-shape")
    for pred in (V.SH.rule, V.rule):
        for shape, n in graph.subject_objects(pred):
            add_target(n, shape, "shape-to-rule")
    data = _optional(graph, root, V.data)
    blocks = _optional(graph, root, X.blocks)
    if data is not None and blocks is not None:
        raise RDFSyntaxError("Ambiguous DATA encoding")
    for block in ([data] if data is not None else _rdf_list(graph, blocks)):
        triples = [_head_template(graph, n) for n in _rdf_list(graph, block)]
        if any(_variables_in_pattern(t) for t in triples):
            raise RDFSyntaxError("DATA must be ground")
        rs.data_blocks.append(DataBlock(triples))
    return rs


def parse_rdf_file(path: str, fmt: str | None = None, extensions: bool = False) -> RuleSet:
    rs = parse_rdf_rule_set(load_graph(path, format=fmt), extensions)
    rs.source = Path(path).resolve().as_uri()
    return rs
