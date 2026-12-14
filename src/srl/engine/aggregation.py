"""SPARQL-RL §6 grouping over a multiset of mappings."""

from collections.abc import Callable

import pyoxigraph as ox
from rdflib import Literal
from rdflib.term import Node

from ..ast import AggregateName, AggregationFunction, GroupElement
from ..rdf.adapter import from_ox, to_ox
from .expressions import is_numeric, numeric_add
from .solutions import SolutionMapping


def aggregate(function: AggregationFunction, rows: list[SolutionMapping]) -> Node | None:
    arg = function.argument
    if arg is None:
        if function.distinct:
            return Literal(len({frozenset(r.bindings.items()) for r in rows}))
        return Literal(len(rows))
    values = [r.bindings[arg.name] for r in rows if arg in r]
    if function.distinct:
        values = list(dict.fromkeys(values))
    if function.name == AggregateName.COUNT:
        return Literal(len(values))
    if function.name == AggregateName.SUM:
        total: Node | None = Literal(0)
        for value in values:
            if not is_numeric(value) or total is None:
                return None
            total = numeric_add(total, value)
        return total
    if not values:
        return None
    # Use SPARQL ORDER BY semantics for heterogeneous RDF terms.
    store = ox.Store()
    pred = ox.NamedNode("urn:srl:value")
    store.extend(ox.Quad(ox.BlankNode(), pred, to_ox(value)) for value in values)
    result = store.query(f"SELECT ({function.name.value}(?v) AS ?r) WHERE {{?s ?p ?v}}")
    assert isinstance(result, ox.QuerySolutions)
    term = next(result)["r"]
    return None if term is None else from_ox(term)


def group(
    element: GroupElement,
    incoming: list[SolutionMapping],
    evaluate: Callable[[SolutionMapping], list[SolutionMapping]],
) -> list[SolutionMapping]:
    result = []
    keys = [k.name for k in element.keys]
    for outer in incoming:
        seed = SolutionMapping({k: outer.bindings[k] for k in keys if k in outer})
        partitions: dict[tuple[Node, ...], list[SolutionMapping]] = {} if keys else {(): []}
        for row in evaluate(seed):
            partitions.setdefault(tuple(row.bindings[k] for k in keys), []).append(row)
        for key, rows in partitions.items():
            bindings = {**outer.bindings, **dict(zip(keys, key))}
            for assignment in element.aggregations:
                value = aggregate(assignment.function, rows)
                if value is None:
                    break
                bindings[assignment.variable.name] = value
            else:
                result.append(SolutionMapping(bindings))
    return result
