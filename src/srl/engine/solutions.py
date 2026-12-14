"""Multiset solution algebra and recursive RDF 1.2 pattern matching."""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Union

from rdflib import BNode, Graph
from rdflib import Literal as RDFLiteral
from rdflib import URIRef
from rdflib.namespace import XSD
from rdflib.term import Node

from ..ast.nodes import (
    IRI,
    BlankNode,
    InversePath,
    Literal,
    PathSequence,
    PropertyPath,
)
from ..ast.nodes import RDFTerm as SyntaxTerm
from ..ast.nodes import (
    TriplePattern,
    TripleTemplate,
    TripleTerm,
    Variable,
)
from ..rdf.adapter import DirectionalLiteral, RDFTripleTerm

RDFTerm = Node


@dataclass(frozen=True)
class SolutionMapping:
    """
    A solution mapping μ: V → T where V is a set of variables
    and T is the set of RDF terms.

    From Section 5.1:
    "A solution mapping μ is a partial function from variables to RDF terms."
    """

    bindings: Dict[str, RDFTerm] = field(default_factory=dict)
    bnodes: dict[str, BNode] = field(default_factory=dict, compare=False, repr=False)

    def __getitem__(self, var: Union[str, Variable]) -> Optional[RDFTerm]:
        """Get the binding for a variable."""
        var_name = var.name if isinstance(var, Variable) else var
        return self.bindings.get(var_name)

    def __contains__(self, var: Union[str, Variable]) -> bool:
        """Check if a variable has a binding."""
        var_name = var.name if isinstance(var, Variable) else var
        return var_name in self.bindings

    def domain(self) -> Set[str]:
        """Return the domain of the mapping (set of bound variables)."""
        return set(self.bindings.keys())

    def is_defined_for(self, var: Union[str, Variable]) -> bool:
        """Check if the mapping is defined for a variable."""
        return var in self

    def __repr__(self) -> str:
        items = [f"{k}: {v}" for k, v in self.bindings.items()]
        return "{" + ", ".join(items) + "}"


def compatible(mu1: SolutionMapping, mu2: SolutionMapping) -> bool:
    """
    Check if two solution mappings are compatible.

    From Section 5.1:
    "Two solution mappings μ₁ and μ₂ are compatible if for every variable v
    in dom(μ₁) ∩ dom(μ₂), it holds that μ₁(v) = μ₂(v)."

    Args:
        mu1: First solution mapping
        mu2: Second solution mapping

    Returns:
        True if mappings are compatible, False otherwise
    """
    common_vars = mu1.domain() & mu2.domain()

    for var in common_vars:
        if mu1[var] != mu2[var]:
            return False

    return True


def merge(mu1: SolutionMapping, mu2: SolutionMapping) -> Optional[SolutionMapping]:
    """
    Merge two compatible solution mappings.

    From Section 5.1:
    "If μ₁ and μ₂ are compatible, then μ₁ ∪ μ₂ is a solution mapping whose
    domain is dom(μ₁) ∪ dom(μ₂) and μ₁ ∪ μ₂(v) = μ₁(v) if v ∈ dom(μ₁),
    otherwise μ₁ ∪ μ₂(v) = μ₂(v)."

    Args:
        mu1: First solution mapping
        mu2: Second solution mapping

    Returns:
        Merged solution mapping if compatible, None otherwise
    """
    if not compatible(mu1, mu2):
        return None

    merged_bindings = {**mu1.bindings, **mu2.bindings}
    return SolutionMapping(bindings=merged_bindings)


def substitute_term(
    term: SyntaxTerm, mu: SolutionMapping, bnode_map: dict[str, BNode] | None = None
) -> Node:
    if isinstance(term, Variable):
        value = mu[term]
        if value is None:
            raise ValueError(f"Unbound variable {term}")
        return value
    if isinstance(term, IRI):
        return URIRef(term.value)
    if isinstance(term, BlankNode):
        if bnode_map is None:
            return BNode(term.label)
        return bnode_map.setdefault(term.label, BNode())
    if isinstance(term, TripleTerm):
        pred = substitute_term(term.predicate, mu, bnode_map)
        if not isinstance(pred, URIRef):
            raise ValueError("Invalid triple-term predicate")
        return RDFTripleTerm(
            substitute_term(term.subject, mu, bnode_map),
            pred,
            substitute_term(term.object, mu, bnode_map),
        )
    if term.direction:
        return DirectionalLiteral(term.value, term.language or "", term.direction)
    dt = URIRef(term.datatype.value) if term.datatype else None
    return RDFLiteral(
        term.value, lang=term.language, datatype=dt if dt != XSD.string else None, normalize=False
    )


def substitute_triple_template(
    template: TripleTemplate, mu: SolutionMapping, bnode_map: dict[str, BNode] | None = None
) -> tuple[Node, Node, Node] | None:
    try:
        s, p, o = (
            substitute_term(t, mu, bnode_map)
            for t in (template.subject, template.predicate, template.object)
        )
        if isinstance(s, (RDFLiteral, DirectionalLiteral)) or not isinstance(p, URIRef):
            return None
        return s, p, o
    except ValueError:
        return None


def _match(term: SyntaxTerm, node: Node, bindings: dict[str, Node]) -> bool:
    if isinstance(term, (Variable, BlankNode)):
        key = term.name if isinstance(term, Variable) else "_:" + term.label
        return bindings.setdefault(key, node) == node
    if isinstance(term, TripleTerm):
        return (
            isinstance(node, RDFTripleTerm)
            and _match(term.subject, node.subject, bindings)
            and _match(term.predicate, node.predicate, bindings)
            and _match(term.object, node.object, bindings)
        )
    return substitute_term(term, SolutionMapping()) == node


def _constant(term: SyntaxTerm) -> Node | None:
    return substitute_term(term, SolutionMapping()) if isinstance(term, (IRI, Literal)) else None


def graphMatch(
    graph: Graph, pattern: TriplePattern, active_graph: Graph | None = None
) -> list[SolutionMapping]:
    target = active_graph if active_graph is not None else graph
    pred = pattern.predicate
    if isinstance(pred, (InversePath, PathSequence)):
        return graphMatchWithPath(target, pattern.subject, pred, pattern.object)
    solutions = []
    for s, p, o in target.triples(
        (_constant(pattern.subject), _constant(pred), _constant(pattern.object))
    ):
        bindings: dict[str, Node] = {}
        if (
            _match(pattern.subject, s, bindings)
            and _match(pred, p, bindings)
            and _match(pattern.object, o, bindings)
        ):
            solutions.append(SolutionMapping(bindings))
    return solutions


def graphMatchWithPath(
    graph: Graph,
    subject_pattern: SyntaxTerm,
    path: PropertyPath,
    object_pattern: SyntaxTerm,
    active_graph: Graph | None = None,
) -> list[SolutionMapping]:
    solutions = []
    for s, o in evaluate_path(active_graph if active_graph is not None else graph, path):
        bindings: dict[str, Node] = {}
        if _match(subject_pattern, s, bindings) and _match(object_pattern, o, bindings):
            solutions.append(SolutionMapping(bindings))
    return solutions


def evaluate_path(graph: Graph, path: PropertyPath) -> list[tuple[Node, Node]]:
    """Keep one occurrence per route, including routes with equal endpoints."""
    if isinstance(path, IRI):
        return [(s, o) for s, _, o in graph.triples((None, URIRef(path.value), None))]
    if isinstance(path, InversePath):
        return [(o, s) for s, o in evaluate_path(graph, path.path)]
    current = evaluate_path(graph, path.elements[0])
    for part in path.elements[1:]:
        index: dict[Node, list[Node]] = {}
        for s, o in evaluate_path(graph, part):
            index.setdefault(s, []).append(o)
        current = [(s, o) for s, m in current for o in index.get(m, [])]
    return current


def join(omega1: List[SolutionMapping], omega2: List[SolutionMapping]) -> List[SolutionMapping]:
    """
    Join two sets of solution mappings.

    From SPARQL semantics:
    "Join(Ω₁, Ω₂) = { μ₁ ∪ μ₂ | μ₁ ∈ Ω₁, μ₂ ∈ Ω₂, and μ₁ and μ₂ are compatible }"

    Implemented as a hash join on the shared variables. Within a single rule-body
    evaluation each Ω is *domain-homogeneous* (every mapping binds the same
    variables — see ``eval_rule``), so the shared-variable set computed from
    representative mappings applies to all, and mappings that agree on the shared
    variables are necessarily compatible. If that invariant does not hold the
    code falls back to the O(n·m) nested-loop join, so the result is identical
    either way.

    Args:
        omega1: First set of solution mappings
        omega2: Second set of solution mappings

    Returns:
        List of joined solution mappings
    """
    if not omega1 or not omega2:
        return []

    dom1 = omega1[0].domain()
    dom2 = omega2[0].domain()
    homogeneous = all(mu.domain() == dom1 for mu in omega1) and all(
        mu.domain() == dom2 for mu in omega2
    )

    if not homogeneous:
        # Defensive fallback: heterogeneous domains are not produced by normal
        # rule evaluation, but keep the general (correct) semantics if they occur.
        result = []
        for mu1 in omega1:
            for mu2 in omega2:
                merged = merge(mu1, mu2)
                if merged is not None:
                    result.append(merged)
        return result

    shared = tuple(dom1 & dom2)

    # No shared variables: every pair is compatible → cartesian product.
    if not shared:
        return [
            SolutionMapping(bindings={**mu1.bindings, **mu2.bindings})
            for mu1 in omega1
            for mu2 in omega2
        ]

    # Index omega2 by the tuple of its shared-variable values.
    index: Dict[tuple, List[SolutionMapping]] = {}
    for mu2 in omega2:
        key = tuple(mu2.bindings[v] for v in shared)
        index.setdefault(key, []).append(mu2)

    result = []
    for mu1 in omega1:
        key = tuple(mu1.bindings[v] for v in shared)
        bucket = index.get(key)
        if not bucket:
            continue
        for mu2 in bucket:
            # mu1 and mu2 agree on every shared variable (same key) and their
            # remaining domains are disjoint, so they are compatible: merge
            # directly without re-running the compatibility check.
            result.append(SolutionMapping(bindings={**mu1.bindings, **mu2.bindings}))

    return result


def extend(mu: SolutionMapping, var: Variable, value: RDFTerm) -> SolutionMapping:
    """
    Extend a solution mapping with a new variable binding.

    Used for SET operations in rule bodies.

    Args:
        mu: Existing solution mapping
        var: Variable to bind
        value: RDF term to bind to variable

    Returns:
        New solution mapping with additional binding
    """
    new_bindings = {**mu.bindings, var.name: value}
    return SolutionMapping(bindings=new_bindings, bnodes=mu.bnodes)
