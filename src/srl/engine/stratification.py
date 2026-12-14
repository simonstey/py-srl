"""SPARQL 1.2 RL §§4.3–4.4. Dependency graph and stratification."""

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

from rdflib import Graph, URIRef
from rdflib.namespace import RDF, RDFS

from ..ast import GroupElement, PropertyPath, RDFTerm
from ..ast.nodes import (
    IRI,
    BlankNode,
    InversePath,
    Literal,
    NegationElement,
    PathSequence,
    Rule,
    RuleSet,
    TargetedRule,
    TriplePattern,
    TripleTemplate,
    TripleTerm,
    Variable,
)
from ..shapes.model import NodeShape

OPEN = "open"
CLOSED = "closed"


class StratificationError(Exception):
    """Raised when a rule set violates the stratification condition."""

    pass


@dataclass
class StratificationLayer:
    """A stratification layer: disjoint sets of run-once and general rules.

    ``targeted`` holds indices into ``RuleSet.targeted_rules`` for the opt-in
    rule-to-shape targeting extension; it is empty on the spec-conformant path.
    """

    once: List[int] = field(default_factory=list)
    general: List[int] = field(default_factory=list)
    targeted: List[int] = field(default_factory=list)

    def all_indices(self) -> List[int]:
        return self.once + self.general


# ---------------------------------------------------------------------------
# "Possibly match" between a triple pattern and a triple template
# ---------------------------------------------------------------------------


def _path_predicate_iris(path: PropertyPath) -> Set[str]:
    """IRIs that a property path could traverse (for matching purposes)."""
    if isinstance(path, IRI):
        return {path.value}
    if isinstance(path, InversePath):
        return _path_predicate_iris(path.path)
    if isinstance(path, PathSequence):
        iris: Set[str] = set()
        for e in path.elements:
            iris |= _path_predicate_iris(e)
        return iris
    return set()


def _expand(pattern: TriplePattern) -> Iterator[TriplePattern]:
    counter = 0

    def walk(
        left: RDFTerm, path: PropertyPath | Variable, right: RDFTerm
    ) -> Iterator[TriplePattern]:
        nonlocal counter
        if isinstance(path, InversePath):
            yield from walk(right, path.path, left)
        elif isinstance(path, PathSequence):
            for i, part in enumerate(path.elements):
                counter += 1
                end = right if i == len(path.elements) - 1 else Variable(f"/path/{counter}")
                yield from walk(left, part, end)
                left = end
        else:
            yield TriplePattern(left, path, right)

    yield from walk(pattern.subject, pattern.predicate, pattern.object)


# Scope 0 is the pattern, scope 1 the head. An occurs check rules out
# equations such as ?x = <<( :s :p ?x )>> even across chains of bindings.
type Scoped = tuple[int, RDFTerm]


def possibly_matches(pattern: TriplePattern, template: TripleTemplate) -> bool:
    if isinstance(pattern.predicate, (InversePath, PathSequence)):
        return any(possibly_matches(p, template) for p in _expand(pattern))
    bindings: dict[Scoped, Scoped] = {}

    def deref(value: Scoped) -> Scoped:
        while value in bindings:
            value = bindings[value]
        return value

    def occurs(key: Scoped, value: Scoped) -> bool:
        side, term = deref(value)
        if isinstance(term, TripleTerm):
            return any(occurs(key, (side, t)) for t in (term.subject, term.predicate, term.object))
        return key == (side, term)

    def variable(key: Scoped) -> bool:
        return isinstance(key[1], Variable) or (key[0] == 0 and isinstance(key[1], BlankNode))

    def unify(a: Scoped, b: Scoped) -> bool:
        a, b = deref(a), deref(b)
        if a == b:
            return True
        if variable(a) or variable(b):
            if not variable(a):
                a, b = b, a
            if occurs(a, b):
                return False
            bindings[a] = b
            return True
        x, y = a[1], b[1]
        if isinstance(x, TripleTerm) and isinstance(y, TripleTerm):
            return all(
                unify((a[0], l), (b[0], r))
                for l, r in zip(
                    (x.subject, x.predicate, x.object), (y.subject, y.predicate, y.object)
                )
            )
        if isinstance(x, Literal) and isinstance(y, Literal):
            from .solutions import SolutionMapping, substitute_term

            return substitute_term(x, SolutionMapping()) == substitute_term(y, SolutionMapping())
        return x == y

    return (
        unify((0, pattern.subject), (1, template.subject))
        and unify((0, pattern.predicate), (1, template.predicate))
        and unify((0, pattern.object), (1, template.object))
    )


def pattern_depends_on_rule(pattern: TriplePattern, rule: Rule) -> bool:
    """A triple pattern depends on a rule if it could match any head template."""
    return any(possibly_matches(pattern, t) for t in rule.head.templates)


# ---------------------------------------------------------------------------
# Rule-to-shape targeting gate (opt-in extension, not part of the SRL spec)
# ---------------------------------------------------------------------------


def shape_referenced_predicates(shape: NodeShape) -> Set[str]:
    """Predicate IRIs a shape reads when selecting/validating its focus nodes.

    Covers the shape's targets (``targetClass``/``class`` read ``rdf:type``;
    ``targetSubjectsOf``/``targetObjectsOf`` read their predicate) and the
    predicate IRIs of every property shape's (simple) path plus its value-type
    ``class`` constraints. Complex (non-``URIRef``) property paths are skipped
    best-effort. Used to place a targeted rule strictly above any rule whose
    head could change the shape's conformance verdict.
    """
    preds: Set[str] = set()

    def _add_class_read() -> None:
        preds.add(str(RDF.type))

    for name, obj in shape.targets:
        if name == "targetClass":
            _add_class_read()
        elif name in ("targetSubjectsOf", "targetObjectsOf"):
            if isinstance(obj, URIRef):
                preds.add(str(obj))

    for c in shape.constraints:
        if c.kind == "class":
            _add_class_read()

    for ps in shape.property_shapes:
        if isinstance(ps.path, URIRef):
            preds.add(str(ps.path))
        for c in ps.constraints:
            if c.kind == "class":
                _add_class_read()

    return preds


def _head_predicate_iris(rule: Rule) -> Tuple[Set[str], bool]:
    """Return (IRI predicate strings a rule's head can assert, has_variable_pred).

    A variable in a head predicate position is a wildcard: it could assert any
    predicate, so callers must treat it as matching any referenced predicate.
    """
    iris: Set[str] = set()
    has_var = False
    for t in rule.head.templates:
        pred = t.predicate
        if isinstance(pred, IRI):
            iris.add(pred.value)
        elif isinstance(pred, Variable):
            has_var = True
    return iris, has_var


# ---------------------------------------------------------------------------
# Dependency graph construction  (#dependency-graph-construction-algorithm)
# ---------------------------------------------------------------------------


def _merge_label(old: str, new: str) -> str:
    """Closed dependency overrides open dependency."""
    if old == OPEN and new == OPEN:
        return OPEN
    return CLOSED


def _body_pattern_dependencies(rule: Rule) -> List[Tuple[TriplePattern, str]]:
    """
    Ignore grounded reads and mark negation and group dependencies closed.
    The caller promotes all edges of run-once rules to closed.
    """
    deps: List[Tuple[TriplePattern, str]] = []
    if rule.evalground:
        return deps
    for element in rule.body.elements:
        if isinstance(element, TriplePattern):
            deps.append((element, OPEN))
        elif isinstance(element, NegationElement) and not element.evalground:
            deps.extend((p, CLOSED) for p in element.body_patterns if isinstance(p, TriplePattern))
        elif isinstance(element, GroupElement):
            deps.extend((p, CLOSED) for p in element.pattern if isinstance(p, TriplePattern))
    return deps


def _head_predicate_index(
    rules: List[Rule],
) -> Tuple[Dict[str, Set[int]], Set[int]]:
    """Index rules by the predicate IRIs their head templates can assert.

    Returns ``(by_iri, wildcard)`` where ``by_iri[p]`` is the set of rule
    indices with a head template whose predicate is the IRI ``p``, and
    ``wildcard`` is the set of rule indices with any head template whose
    predicate is a variable (which can match any pattern predicate).
    """
    by_iri: Dict[str, Set[int]] = {}
    wildcard: Set[int] = set()
    for j, r in enumerate(rules):
        for t in r.head.templates:
            pred = t.predicate
            if isinstance(pred, IRI):
                by_iri.setdefault(pred.value, set()).add(j)
            elif isinstance(pred, Variable):
                wildcard.add(j)
    return by_iri, wildcard


def _candidate_rule_indices(
    pattern: TriplePattern,
    n: int,
    by_iri: Dict[str, Set[int]],
    wildcard: Set[int],
) -> Set[int]:
    """Rules whose head *could* match ``pattern`` on its predicate position.

    A sound over-approximation: any rule that ``possibly_matches`` could accept
    is included. A variable pattern predicate matches every rule; an IRI or path
    predicate matches only rules asserting one of those IRIs, plus wildcard
    (variable-predicate-head) rules.
    """
    pred = pattern.predicate
    if isinstance(pred, Variable):
        return set(range(n))  # matches any head predicate; cannot prune
    if isinstance(pred, IRI):
        keys = {pred.value}
    elif isinstance(pred, (InversePath, PathSequence)):
        keys = _path_predicate_iris(pred)
    else:
        return set(range(n))  # unknown predicate form: be safe, test all

    candidates = set(wildcard)
    for k in keys:
        candidates |= by_iri.get(k, set())
    return candidates


def build_dependency_graph(rules: List[Rule]) -> Dict[Tuple[int, int], str]:
    """
    Build the dependency graph as a map (R1_index, R2_index) -> label.
    Implements the buildDependencyGraph algorithm.

    Rules are indexed by head-template predicate so each body pattern is only
    tested against rules whose head could plausibly match it, rather than all
    rules; ``possibly_matches`` still runs on every candidate, so the result is
    identical to the naive O(rules²) construction.
    """
    edge_labels: Dict[Tuple[int, int], str] = {}
    n = len(rules)
    by_iri, wildcard = _head_predicate_index(rules)

    for i, r1 in enumerate(rules):
        body_deps = _body_pattern_dependencies(r1)

        # A rule with an assignment element, or a blank node in its head,
        # forces every one of its dependencies to be closed.
        force_closed = r1.is_run_once()

        for pattern, dep_label in body_deps:
            label = CLOSED if force_closed else dep_label
            for j in _candidate_rule_indices(pattern, n, by_iri, wildcard):
                if pattern_depends_on_rule(pattern, rules[j]):
                    key = (i, j)
                    if key in edge_labels:
                        edge_labels[key] = _merge_label(edge_labels[key], label)
                    else:
                        edge_labels[key] = label

    return edge_labels


# ---------------------------------------------------------------------------
# Stratification condition  (#stratification-condition)
# ---------------------------------------------------------------------------


def _has_recursive_closed_dependency(n: int, edges: Dict[Tuple[int, int], str]) -> bool:
    """
    True if some cycle in the dependency graph involves a closed edge, i.e.
    there is a recursive dependency involving a closed dependency.
    """
    # Build adjacency for reachability.
    adj: Dict[int, List[int]] = {i: [] for i in range(n)}
    for a, b in edges:
        adj[a].append(b)

    # Precompute reachability (transitive closure) via DFS from each node.
    def reachable_from(src: int) -> Set[int]:
        seen: Set[int] = set()
        stack = [src]
        while stack:
            u = stack.pop()
            for v in adj[u]:
                if v not in seen:
                    seen.add(v)
                    stack.append(v)
        return seen

    reach = {i: reachable_from(i) for i in range(n)}

    # A closed edge (a -> b) lies on a cycle iff a is reachable from b.
    for (a, b), label in edges.items():
        if label == CLOSED and a in reach[b]:
            return True
    return False


def check_stratification_condition(rules: List[Rule], edges: Dict[Tuple[int, int], str]) -> None:
    """Raise StratificationError if the stratification condition is violated."""
    if _has_recursive_closed_dependency(len(rules), edges):
        raise StratificationError(
            "Stratification condition violated: a recursive dependency involves "
            "a closed dependency (negation, assignment, or blank-node head in a cycle)."
        )


# ---------------------------------------------------------------------------
# Stratification algorithm  (#stratification-algorithm)
# ---------------------------------------------------------------------------


def _assign_stratum_numbers(n: int, edges: Dict[Tuple[int, int], str]) -> List[int]:
    """
    Assign a stratum number to each rule:
      * open edge  p -> q : stratum(p) >= stratum(q)
      * closed edge p -> q : stratum(p) >  stratum(q)
    Iterate to a fixpoint. The limit guard catches an unbounded stratification
    (a violation of the stratification condition that escaped earlier checks).
    """
    stratum = [0] * n
    limit = n + 1

    changed = True
    while changed:
        changed = False
        for (p, q), label in edges.items():
            if label == OPEN:
                if stratum[p] < stratum[q]:
                    stratum[p] = stratum[q]
                    changed = True
            else:  # CLOSED
                if stratum[p] <= stratum[q]:
                    new_stratum = stratum[q] + 1
                    if new_stratum > limit:
                        raise StratificationError(
                            "Stratification error: unbounded stratification "
                            "(stratification condition violated)."
                        )
                    stratum[p] = new_stratum
                    changed = True

    return stratum


def _add_edge(edges: Dict[Tuple[int, int], str], key: Tuple[int, int], label: str) -> None:
    """Add/merge an edge label into the edge map (closed overrides open)."""
    if key in edges:
        edges[key] = _merge_label(edges[key], label)
    else:
        edges[key] = label


def _build_combined_edges(
    rules: List[Rule],
    targeted_rules: List["TargetedRule"],
    shapes_graph: Optional[Graph],
) -> Dict[Tuple[int, int], str]:
    """Build the dependency graph over plain rules (0..n-1) and targeted rules
    (vertex ``n + t`` for ``targeted_rules[t]``), for the opt-in targeting
    extension.

    Adds, on top of the plain-rule dependency graph:
      * body-pattern dependencies of/onto targeted rules (open/closed as usual);
      * a **closed** *gate* edge from each targeted rule to any rule (plain or
        targeted) whose head could assert a predicate the targeted rule's shape
        reads — so the targeted rule lands strictly above rules that can change
        its shape's conformance verdict.
    """
    n = len(rules)
    m = len(targeted_rules)
    all_rules = rules + [t.rule for t in targeted_rules]
    edges = build_dependency_graph(all_rules)
    if shapes_graph is not None:
        from ..shapes import load_shape

        for t in range(m):
            tr = targeted_rules[t]
            shape = load_shape(shapes_graph, URIRef(tr.shape.value))
            refs = shape_referenced_predicates(shape)
            if not refs:
                continue
            for vj, rj in enumerate(all_rules):
                if vj == n + t:
                    continue
                iris, has_var = _head_predicate_iris(rj)
                if has_var or (iris & refs):
                    _add_edge(edges, (n + t, vj), CLOSED)

    return edges


def stratify(rule_set: RuleSet, shapes_graph: Optional[Graph] = None) -> List[StratificationLayer]:
    """
    Stratify a rule set into an ordered sequence of (once, general[, targeted])
    layers.

    Args:
        rule_set: the rule set to stratify.
        shapes_graph: shapes graph for the opt-in rule-to-shape targeting
            extension. When ``rule_set.targeted_rules`` is non-empty and a
            shapes graph is given, targeted rules are placed in strata as
            closed-dependency gate vertices; otherwise targeting is ignored.

    Raises:
        StratificationError: if the stratification condition is violated.
    """
    rules = rule_set.rules
    targeted_rules = rule_set.targeted_rules
    n = len(rules)
    m = len(targeted_rules)

    if n == 0 and m == 0:
        return []

    if m == 0:
        edges = build_dependency_graph(rules)
    else:
        edges = _build_combined_edges(rules, targeted_rules, shapes_graph)

    total = n + m
    if _has_recursive_closed_dependency(total, edges):
        raise StratificationError(
            "Stratification condition violated: a recursive dependency involves "
            "a closed dependency (negation, run-once rule, or a "
            "shape-targeting gate in a cycle)."
        )
    stratum = _assign_stratum_numbers(total, edges)

    max_stratum = max(stratum) if stratum else 0
    layers = [StratificationLayer() for _ in range(max_stratum + 1)]
    for i in range(n):
        s = stratum[i]
        rule = rules[i]
        rule.layer = s
        if rule.is_run_once():
            layers[s].once.append(i)
        else:
            layers[s].general.append(i)
    for t in range(m):
        s = stratum[n + t]
        targeted_rules[t].layer = s
        layers[s].targeted.append(t)

    return layers


# ---------------------------------------------------------------------------
# Backwards-compatible helper: flat list of rule-index layers.
# ---------------------------------------------------------------------------


def stratify_rules(rule_set: RuleSet) -> List[List[int]]:
    """
    Stratify a rule set, returning a flat list of rule-index layers (each layer
    is once-rules followed by general-rules). Prefer :func:`stratify` when the
    once/general distinction is needed.
    """
    return [layer.all_indices() for layer in stratify(rule_set)]
