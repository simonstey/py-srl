"""SPARQL scalar evaluation with RDF terms bound as Oxigraph substitutions.

Only operators and function names from the grammar enter the query text.
No rule text, graph values or application-supplied identifiers are interpolated.
"""

import logging
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Sequence

import pyoxigraph as ox
from rdflib import BNode, Graph, Literal, URIRef
from rdflib.namespace import XSD
from rdflib.term import Node

from ..ast import BinaryOp, BinaryOperator, BuiltInCall, Expression, FunctionCall, UnaryOp
from ..rdf.adapter import from_ox, to_ox
from .solutions import SolutionMapping, substitute_term


class EvaluationError(Exception):
    """Rule-set evaluation could not be completed."""


@dataclass
class ExpressionContext:
    now: Literal = field(default_factory=lambda: Literal(datetime.now(timezone.utc)))
    base: str | None = None


_NUMERIC_DATATYPES = frozenset(
    (
        XSD.integer,
        XSD.decimal,
        XSD.double,
        XSD.float,
        XSD.int,
        XSD.long,
        XSD.short,
        XSD.byte,
        XSD.nonNegativeInteger,
        XSD.positiveInteger,
        XSD.unsignedLong,
        XSD.unsignedInt,
        XSD.unsignedShort,
        XSD.unsignedByte,
        XSD.nonPositiveInteger,
        XSD.negativeInteger,
    )
)


_BUILTINS = frozenset(
    "STR LANG LANGMATCHES LANGDIR DATATYPE IRI URI BNODE ABS CEIL FLOOR ROUND CONCAT SUBSTR STRLEN REPLACE UCASE LCASE ENCODE_FOR_URI CONTAINS STRSTARTS STRENDS STRBEFORE STRAFTER YEAR MONTH DAY HOURS MINUTES SECONDS TIMEZONE TZ NOW UUID STRUUID IF STRLANG STRLANGDIR STRDT SAMETERM ISIRI ISURI ISBLANK ISLITERAL ISNUMERIC HASLANG HASLANGDIR REGEX ISTRIPLE TRIPLE SUBJECT PREDICATE OBJECT".split()
)
_CASTS = frozenset(
    "boolean integer decimal double float dateTime date time string duration dayTimeDuration yearMonthDuration".split()
)
_STORE = ox.Store()
_LOG = logging.getLogger(__name__)


def _ebv_or_error(term: Node | None) -> bool | None:
    if isinstance(term, Literal) and term.value is not None:
        if term.datatype == XSD.boolean:
            return bool(term.value)
        if term.datatype in _NUMERIC_DATATYPES:
            return term.value != 0 and not (
                isinstance(term.value, float) and math.isnan(term.value)
            )
        if term.datatype in (None, XSD.string) and not term.language:
            return len(term) > 0
    return None


def effective_boolean_value(term: Node | None) -> bool:
    return _ebv_or_error(term) is True


def _scalar(op: str, args: Sequence[Node], base: str | None = None) -> Node | None:
    variables = [f"?a{i}" for i in range(len(args))]
    if op in _BUILTINS or op.removeprefix("xsd:") in _CASTS and op.startswith("xsd:"):
        expr = f"{op}({','.join(variables)})"
    elif len(args) == 1 and op in ("!", "+", "-"):
        expr = op + "?a0"
    elif len(args) == 2 and op in {o.value for o in BinaryOperator}:
        expr = f"?a0 {op} ?a1"
    else:
        _LOG.debug("Unsupported SPARQL function %s", op)
        return None
    query = f"PREFIX xsd: <{XSD}> SELECT ({expr} AS ?result) {' '.join(variables)} WHERE {{}}"
    try:
        rows = _STORE.query(
            query,
            base_iri=base,
            substitutions={ox.Variable(f"a{i}"): to_ox(v) for i, v in enumerate(args)},
        )
        assert isinstance(rows, ox.QuerySolutions)
        value = next(rows)["result"]
        if value is None:
            return None
        result = from_ox(value)
        if (
            isinstance(result, Literal)
            and result.datatype == XSD.decimal
            and "." not in str(result)
        ):
            return Literal(str(result) + ".0", datatype=XSD.decimal)
        return result
    except (ValueError, SyntaxError, TypeError, OverflowError) as exc:
        _LOG.debug("Expression %s failed: %s", op, exc)
        return None


def eval_expr(
    expr: Expression,
    mu: SolutionMapping,
    active_graph: Graph | None = None,
    *,
    context: ExpressionContext | None = None,
) -> Node | None:
    """Return None for a SPARQL expression error, including an unbound variable."""
    ctx = context or ExpressionContext()

    def evaluate(child: Expression) -> Node | None:
        return eval_expr(child, mu, active_graph, context=ctx)

    if isinstance(expr, BinaryOp):
        a = evaluate(expr.left)
        if expr.operator in (BinaryOperator.AND, BinaryOperator.OR):
            decisive = expr.operator == BinaryOperator.OR
            x = _ebv_or_error(a)
            if x is decisive:
                return Literal(decisive)
            y = _ebv_or_error(evaluate(expr.right))
            if y is decisive:
                return Literal(decisive)
            return Literal(not decisive) if x is not None and y is not None else None
        b = evaluate(expr.right)
        return _scalar(expr.operator.value, [a, b]) if a is not None and b is not None else None
    if isinstance(expr, UnaryOp):
        val = evaluate(expr.operand)
        return _scalar(expr.operator.value, [val]) if val is not None else None
    if not isinstance(expr, (BuiltInCall, FunctionCall)):
        try:
            return substitute_term(expr, mu)
        except ValueError:
            return None
    if isinstance(expr, FunctionCall):
        local = expr.function.value.removeprefix(str(XSD))
        if local not in _CASTS or not expr.function.value.startswith(str(XSD)):
            _LOG.debug("Unknown function %s", expr.function)
            return None
        name = "xsd:" + local
    else:
        name = expr.function_name.upper()
    if name == "NOW":
        return ctx.now
    if name == "IF":
        test = _ebv_or_error(evaluate(expr.arguments[0]))
        return None if test is None else evaluate(expr.arguments[1 if test else 2])
    if name == "IN":
        lhs = evaluate(expr.arguments[0])
        error = False
        for candidate in expr.arguments[1:]:
            rhs = evaluate(candidate)
            comparison = _scalar("=", [lhs, rhs]) if lhs is not None and rhs is not None else None
            if effective_boolean_value(comparison):
                return Literal(True)
            error |= comparison is None
        return None if error else Literal(False)
    args = []
    for arg in expr.arguments:
        value = evaluate(arg)
        if value is None:
            return None
        args.append(value)
    if name == "BNODE":
        if not args:
            return BNode()
        label = args[0]
        if (
            not isinstance(label, Literal)
            or label.language
            or label.datatype not in (None, XSD.string)
        ):
            return None
        return mu.bnodes.setdefault(str(label), BNode())
    return _scalar(name, args, ctx.base)


def rdf_equal(term1: Node, term2: Node) -> bool:
    return effective_boolean_value(_scalar("=", [term1, term2]))


def numeric_add(term1: Node, term2: Node) -> Node | None:
    return _scalar("+", [term1, term2])


def is_numeric(term: Node) -> bool:
    return (
        isinstance(term, Literal) and term.datatype in _NUMERIC_DATATYPES and term.value is not None
    )


def builtin_year(args: Sequence[Node]) -> Node | None:
    return _scalar("YEAR", args)


def builtin_month(args: Sequence[Node]) -> Node | None:
    return _scalar("MONTH", args)


def builtin_hours(args: Sequence[Node]) -> Node | None:
    return _scalar("HOURS", args)


def builtin_round(args: Sequence[Node]) -> Node | None:
    return _scalar("ROUND", args)


def builtin_ucase(args: Sequence[Node]) -> Node | None:
    return _scalar("UCASE", args)


def builtin_concat(args: Sequence[Node]) -> Node | None:
    return _scalar("CONCAT", args)


def builtin_langmatches(args: Sequence[Node]) -> Node | None:
    return _scalar("LANGMATCHES", args)
