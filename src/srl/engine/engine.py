"""SPARQL 1.2 RL rule-set preparation, inference and query."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import List

from rdflib import BNode, Graph, URIRef
from rdflib.term import Node

from ..ast import (
    Rule,
    RuleBody,
    RuleHead,
    RuleSet,
    TargetedRule,
    validate_rule_set_well_formedness,
    validate_rule_well_formedness,
)
from ..parser import SRLParser
from .expressions import EvaluationError, ExpressionContext
from .imports import ImportPolicy
from .imports import resolve_imports as resolve
from .rules import eval_rule
from .solutions import SolutionMapping, substitute_triple_template
from .stratification import StratificationLayer, stratify


class ExtensionError(Exception):
    """Shape targeting needs explicit opt-in and a shapes graph."""


type Triple = tuple[Node, Node, Node]
type Provenance = list[tuple[Triple, int, int]]


@dataclass
class _Evaluation:
    base: Graph
    combined: Graph
    provenance: Provenance | None = None
    inferred: Graph = field(default_factory=Graph)
    context: ExpressionContext = field(default_factory=ExpressionContext)

    def add(self, t: Triple, rule: int, layer: int) -> None:
        if t not in self.combined:
            self.combined.add(t)
            self.inferred.add(t)
            if self.provenance is not None:
                self.provenance.append((t, rule, layer))


class RuleEngine:
    """Resolve and validate rule documents, then evaluate each call with fresh state."""

    def __init__(
        self,
        rule_set: RuleSet,
        max_iterations: int = 1000,
        *,
        resolve_imports: bool = True,
        base_location: str | None = None,
        import_loader: Callable[[str], str] | None = None,
        import_policy: ImportPolicy | None = None,
        extensions: bool = False,
        shapes_graph: Graph | None = None,
    ) -> None:
        if rule_set.imports:
            policy = import_policy if resolve_imports else ImportPolicy(enabled=False)
            rule_set = resolve(
                rule_set, base_location=base_location, loader=import_loader, policy=policy
            )
        if rule_set.targeted_rules and not extensions:
            raise ExtensionError("Targeted rules require extensions=True")
        validate_rule_set_well_formedness(rule_set)
        self.rule_set = rule_set
        self.max_iterations = max_iterations
        self.extensions = extensions
        self.shapes_graph = shapes_graph
        self.layers: list[StratificationLayer] = []

    def stratify(self) -> None:
        self.layers = stratify(self.rule_set, shapes_graph=self.shapes_graph)

    def _seeds(self, target: TargetedRule | None, graph: Graph) -> Iterator[SolutionMapping]:
        if target is None:
            yield SolutionMapping()
            return
        if self.shapes_graph is None:
            raise ExtensionError("Targeted rules require a shapes_graph")
        from ..shapes import conforms, focus_nodes, load_shape

        shape = load_shape(self.shapes_graph, URIRef(target.shape.value))
        for node in focus_nodes(shape, graph, self.shapes_graph):
            if conforms(node, shape, graph, self.shapes_graph):
                yield SolutionMapping({target.focus_var.name: node})

    def _apply(self, state: _Evaluation, index: int, layer: int) -> None:
        n = len(self.rule_set.rules)
        target = self.rule_set.targeted_rules[index - n] if index >= n else None
        rule = target.rule if target else self.rule_set.rules[index]
        produced: set[Triple] = set()
        for seed in self._seeds(target, state.combined):
            for row in eval_rule(
                rule, state.combined, seed=seed, base=state.base, context=state.context
            ):
                nodes: dict[str, BNode] = {}
                for template in rule.head.templates:
                    triple = substitute_triple_template(template, row, nodes)
                    if triple is not None:
                        produced.add(triple)
        for triple in produced:
            state.add(triple, index, layer)

    def _run(
        self, graph: Graph, inplace: bool = False, provenance: Provenance | None = None
    ) -> _Evaluation:
        if not self.layers:
            self.stratify()
        snapshot = Graph()
        snapshot += graph
        state = (
            _Evaluation(snapshot, graph, provenance)
            if inplace
            else _Evaluation(graph, snapshot, provenance)
        )
        for prefix, ns in graph.namespaces():
            state.inferred.bind(prefix, ns)
            if not inplace:
                state.combined.bind(prefix, ns)
        documents: dict[str | None, dict[str, BNode]] = {}
        for block in self.rule_set.data_blocks:
            nodes = documents.setdefault(block.source, {})
            for template in block.triples:
                triple = substitute_triple_template(template, SolutionMapping(), nodes)
                if triple is not None:
                    state.add(triple, -1, -1)
        for number, layer in enumerate(self.layers):
            once, general = list(layer.once), list(layer.general)
            for t in layer.targeted:
                rule = self.rule_set.targeted_rules[t].rule
                (once if rule.is_run_once() else general).append(len(self.rule_set.rules) + t)
            for i in once:
                self._apply(state, i, number)
            if not general:
                continue
            for iteration in range(self.max_iterations):
                before = len(state.combined)
                for i in general:
                    self._apply(state, i, number)
                if len(state.combined) == before:
                    break
            else:
                raise EvaluationError(
                    f"Stratum {number} did not converge in {self.max_iterations} iterations"
                )
        return state

    def infer(self, graph: Graph) -> Graph:
        """Return GI without mutating the input."""
        return self._run(graph).inferred

    def evaluate(self, graph: Graph, inplace: bool = True, results_only: bool = False) -> Graph:
        """Compute GE, updating the input by default. Results-only requires a copy."""
        if results_only and inplace:
            raise ValueError("results_only=True requires inplace=False")
        return self.infer(graph) if results_only else self._run(graph, inplace).combined

    def evaluate_with_provenance(
        self, graph: Graph, inplace: bool = True
    ) -> tuple[Graph, Provenance]:
        """Return GE and first derivations as (triple, rule, stratum), using -1 for DATA."""
        origins: Provenance = []
        return self._run(graph, inplace, origins).combined, origins

    def query(self, graph: Graph, goal: str | RuleBody) -> list[SolutionMapping]:
        """Evaluate a braced body over GE, preserving duplicate visible bindings."""
        prologue = self.rule_set.prologue
        body = SRLParser().parse_goal(goal, prologue) if isinstance(goal, str) else goal
        rule = Rule(RuleHead([]), body, base=prologue.base)
        validate_rule_well_formedness(rule)
        state = self._run(graph)
        rows = eval_rule(rule, state.combined, base=state.base, context=state.context)
        return [
            SolutionMapping({k: v for k, v in row.bindings.items() if not k.startswith("_:")})
            for row in rows
        ]

    def get_stratum_info(self) -> List[List[int]]:
        """Return each stratum as a flat list of rule indices (once + general)."""
        if not self.layers:
            self.stratify()
        return [layer.all_indices() for layer in self.layers]

    def get_layers(self) -> List[StratificationLayer]:
        """Return the (once, general) stratification layers."""
        if not self.layers:
            self.stratify()
        return self.layers

    def get_rule_count(self) -> int:
        return len(self.rule_set.rules)

    def get_stratum_count(self) -> int:
        if not self.layers:
            self.stratify()
        return len(self.layers)


def evaluate_rules(
    rule_set: RuleSet,
    graph: Graph,
    inplace: bool = True,
    results_only: bool = False,
    max_iterations: int = 1000,
) -> Graph:
    """
    Convenience wrapper around :class:`RuleEngine`.

    With ``results_only=True`` (and ``inplace=False``) the returned graph is the
    inference graph GI (inferred triples excluding the base graph).
    """
    engine = RuleEngine(rule_set, max_iterations=max_iterations)
    return engine.evaluate(graph, inplace=inplace, results_only=results_only)
