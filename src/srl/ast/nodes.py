"""Abstract syntax and well-formedness for the 11 December 2026 SPARQL 1.2 RL draft."""

from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional, Union

# ============================================================================
# RDF Terms and Basic Types
# ============================================================================


@dataclass(frozen=True)
class IRI:
    """An IRI (Internationalized Resource Identifier)."""

    value: str

    def __str__(self) -> str:
        return f"<{self.value}>"


@dataclass(frozen=True)
class Literal:
    """An RDF Literal with optional language tag or datatype."""

    value: str
    language: Optional[str] = None
    datatype: Optional[IRI] = None
    direction: str | None = None

    def __str__(self) -> str:
        if self.language:
            return f'"{self.value}"@{self.language}' + (
                f"--{self.direction}" if self.direction else ""
            )
        elif self.datatype:
            return f'"{self.value}"^^{self.datatype}'
        return f'"{self.value}"'


@dataclass(frozen=True)
class BlankNode:
    """An RDF blank node."""

    label: str

    def __str__(self) -> str:
        return f"_:{self.label}"


@dataclass(frozen=True, eq=True)
class Variable:
    """
    A variable representing a possible RDF term in a triple pattern.

    From spec: "A variable represents a possible RDF term in a triple pattern.
    Variables are also used in expressions."
    """

    name: str

    def __str__(self) -> str:
        return f"?{self.name}"


@dataclass(frozen=True)
class TripleTerm:
    """
    An RDF 1.2 triple term ``<<( s p o )>>``.

    From the abstract syntax: an element of a triple template or triple pattern
    "might be a triple term". Triple terms may nest in the object position.
    Grammar productions [85]-[87] (TripleTerm / TripleTermSubject / Object) and
    [49]-[51] (the variable-free TripleTermData used inside DATA blocks).

    The second (predicate) element must be an IRI or a Variable.
    """

    subject: "RDFTerm"
    predicate: Union[IRI, Variable]
    object: "RDFTerm"

    def __str__(self) -> str:
        return f"<<( {self.subject} {self.predicate} {self.object} )>>"


# Union type for RDF terms (includes triple terms, per the abstract syntax).
RDFTerm = Union[IRI, Literal, BlankNode, Variable, TripleTerm]


# ============================================================================
# Property Paths (body patterns only)
# ============================================================================


@dataclass(frozen=True)
class InversePath:
    """Inverse property path (``^property``). Grammar [92]."""

    path: Union[IRI, "PropertyPath"]

    def __str__(self) -> str:
        return f"^{self.path}"


@dataclass(frozen=True)
class PathSequence:
    """Sequence property path (``path1/path2``). Grammar [91]."""

    elements: List[Union[IRI, "PropertyPath"]]

    def __str__(self) -> str:
        return "/".join(str(e) for e in self.elements)


PropertyPath = Union[IRI, InversePath, PathSequence]


# ============================================================================
# Expressions
# ============================================================================


class BinaryOperator(Enum):
    """Binary operators for expressions."""

    # Logical
    OR = "||"
    AND = "&&"
    # Relational
    EQ = "="
    NE = "!="
    LT = "<"
    GT = ">"
    LE = "<="
    GE = ">="
    IN = "IN"
    NOT_IN = "NOT IN"
    # Arithmetic
    ADD = "+"
    SUB = "-"
    MUL = "*"
    DIV = "/"


class UnaryOperator(Enum):
    """Unary operators for expressions."""

    NOT = "!"
    PLUS = "+"
    MINUS = "-"


@dataclass(frozen=True)
class BinaryOp:
    """Binary operation expression. Grammar [108]-[115]."""

    operator: BinaryOperator
    left: "Expression"
    right: "Expression"


@dataclass(frozen=True)
class UnaryOp:
    """Unary operation expression. Grammar [116]."""

    operator: UnaryOperator
    operand: "Expression"


@dataclass(frozen=True)
class FunctionCall:
    """Function call expression. Grammar [118] FunctionCall / [121] iriOrFunction."""

    function: IRI
    arguments: List["Expression"]


@dataclass(frozen=True)
class BuiltInCall:
    """Built-in function call. Grammar [126] BuiltInCall."""

    function_name: str
    arguments: List["Expression"]


# Expression can be a term, variable, operation, or function call.
Expression = Union[
    RDFTerm,
    BinaryOp,
    UnaryOp,
    FunctionCall,
    BuiltInCall,
]


# ============================================================================
# Triple Patterns and Templates
# ============================================================================


@dataclass(frozen=True)
class TriplePattern:
    """
    A triple pattern is a 3-tuple where each element is a variable or an RDF
    term (which might be a triple term). The predicate (position 2) is an IRI,
    a Variable, or a property path (paths appear only in rule bodies).

    Appears in rule bodies. Grammar family [66]-[93].
    """

    subject: RDFTerm
    predicate: Union[IRI, Variable, PropertyPath]
    object: RDFTerm

    def __str__(self) -> str:
        return f"{self.subject} {self.predicate} {self.object} ."


@dataclass(frozen=True)
class TripleTemplate:
    """
    A triple template is a 3-tuple where each element is a variable or an RDF
    term (which might be a triple term). The predicate (position 2) is an IRI
    or a Variable. Templates have NO property paths.

    Appears in rule heads and (variable-free) in data blocks. Grammar [52]-[65].
    """

    subject: RDFTerm
    predicate: Union[IRI, Variable]
    object: RDFTerm

    def __str__(self) -> str:
        return f"{self.subject} {self.predicate} {self.object} ."


# ============================================================================
# Rule Body Elements
# ============================================================================


@dataclass(frozen=True)
class ConditionExpression:
    """
    A filter element: an expression used to restrict variable values.

    Grammar [16] Filter ::= 'FILTER' Constraint.
    """

    expression: Expression

    def __str__(self) -> str:
        return f"FILTER ({self.expression})"


@dataclass(frozen=True)
class NegationElement:
    """
    A negation element (``NOT { ... }``). Its *negation element body* is a
    sequence of triple pattern elements and filter elements (BodyBasic).

    Grammar [18] Negation ::= 'NOT' 'GROUND'? '{' NegationPattern '}'.
    """

    body_patterns: List[Union[TriplePattern, ConditionExpression]]
    evalground: bool = False

    def __str__(self) -> str:
        patterns_str = " ".join(str(p) for p in self.body_patterns)
        return f"NOT {'GROUND ' if self.evalground else ''}{{ {patterns_str} }}"


@dataclass(frozen=True)
class Assignment:
    """
    An assignment element: a pair of an *assignment variable* and an
    *assignment expression*.

    Grammar [21] Assignment ::= 'SET' '(' Var ':=' Expression ')'.
    """

    variable: Variable  # assignment variable
    expression: Expression  # assignment expression

    def __str__(self) -> str:
        return f"SET ({self.variable} := {self.expression})"


# Union type for rule body elements including group aggregates.
class AggregateName(Enum):
    COUNT = "COUNT"
    MIN = "MIN"
    MAX = "MAX"
    SUM = "SUM"


@dataclass(frozen=True)
class AggregationFunction:
    name: AggregateName
    argument: Variable | None = None
    distinct: bool = False

    def __post_init__(self) -> None:
        if self.name != AggregateName.COUNT and (self.argument is None or self.distinct):
            raise ValueError("Only COUNT accepts DISTINCT or *")

    def __str__(self) -> str:
        return f"{self.name.value}({'DISTINCT ' if self.distinct else ''}{self.argument or '*'})"


@dataclass(frozen=True)
class AggregationAssignment:
    variable: Variable
    function: AggregationFunction

    def __str__(self) -> str:
        return f"{self.variable} := {self.function}"


@dataclass(frozen=True)
class GroupElement:
    keys: tuple[Variable, ...]
    pattern: tuple[TriplePattern | ConditionExpression | Assignment, ...]
    aggregations: tuple[AggregationAssignment, ...]

    def __str__(self) -> str:
        by = " BY " + " ".join(map(str, self.keys)) if self.keys else ""
        return f"GROUP{by} {{ {' '.join(map(str,self.pattern))} }} [{', '.join(map(str,self.aggregations))}]"


RuleBodyElement = Union[
    GroupElement,
    TriplePattern,
    ConditionExpression,
    NegationElement,
    Assignment,
]


# ============================================================================
# Rules and Rule Sets
# ============================================================================


@dataclass(frozen=True)
class RuleHead:
    """A rule head is a sequence of triple templates."""

    templates: List[TripleTemplate]

    def __str__(self) -> str:
        return " ".join(str(t) for t in self.templates)


@dataclass(frozen=True)
class RuleBody:
    """A rule body is a sequence of rule body elements."""

    elements: List[RuleBodyElement]

    def __str__(self) -> str:
        return " ".join(str(e) for e in self.elements)


def _term_contains_blank_node(term: object) -> bool:
    """Recursively test whether an RDF term is/contains a blank node."""
    if isinstance(term, BlankNode):
        return True
    if isinstance(term, TripleTerm):
        return (
            _term_contains_blank_node(term.subject)
            or _term_contains_blank_node(term.predicate)
            or _term_contains_blank_node(term.object)
        )
    return False


@dataclass
class Rule:
    """
    A rule is a pair of a rule head and a rule body, optionally identified by
    a URI. Use ``RULE iri? { head } WHERE GROUND? { body }``. Legacy forms
    are normalized during parsing.
    """

    head: RuleHead
    body: RuleBody
    iri: Optional[IRI] = None  # optional rule identifier

    # Stratification metadata (computed during analysis)
    layer: Optional[int] = None
    depends_on: List["Rule"] = field(default_factory=list)
    evalground: bool = False
    base: IRI | None = field(default=None, compare=False)
    version: str | None = field(default=None, compare=False)
    source: str | None = field(default=None, compare=False)
    line: int | None = field(default=None, compare=False)

    def has_assignment(self) -> bool:
        """True if the body contains an assignment element."""
        return any(isinstance(e, Assignment) for e in self.body.elements)

    def head_has_blank_node(self) -> bool:
        """True if any head triple template contains a blank node."""
        for t in self.head.templates:
            if (
                _term_contains_blank_node(t.subject)
                or _term_contains_blank_node(t.predicate)
                or _term_contains_blank_node(t.object)
            ):
                return True
        return False

    def is_run_once(self) -> bool:
        """
        Assignments, groups, fresh head nodes and variable-containing head
        triple terms require a single application per stratum.
        """
        return (
            self.has_assignment()
            or self.head_has_blank_node()
            or any(isinstance(e, GroupElement) for e in self.body.elements)
            or any(
                isinstance(term, TripleTerm) and _variables_in_term(term)
                for t in self.head.templates
                for term in (t.subject, t.object)
            )
        )

    def __str__(self) -> str:
        prefix = f"RULE {self.iri} " if self.iri else "RULE "
        return f"{prefix}{{ {self.head} }} WHERE {'GROUND ' if self.evalground else ''}{{ {self.body} }}"

    def __hash__(self) -> int:
        return id(self)


@dataclass
class TargetedRule:
    """A rule tied to a SHACL shape (opt-in extension, not part of the SRL spec).

    The rule fires only for the shape's target focus nodes that conform to the
    shape; ``focus_var`` is pre-bound to each focus node when the body evaluates.
    """

    rule: Rule
    focus_var: Variable
    shape: IRI
    direction: str = "rule-to-shape"  # or "shape-to-rule"
    layer: Optional[int] = None

    def __hash__(self) -> int:
        return id(self)


@dataclass(frozen=True)
class DataBlock:
    """
    A data block is a set of ground triples (no variables, no paths) added to
    the inference graph as additional facts.

    Grammar [12] Data ::= 'DATA' '{' DataTriplesBlock? '}'.
    """

    triples: List[TripleTemplate]
    source: str | None = field(default=None, compare=False)
    version: str | None = field(default=None, compare=False)

    def __str__(self) -> str:
        triples_str = " ".join(str(t) for t in self.triples)
        return f"DATA {{ {triples_str} }}"


# ============================================================================
# Declarations (TRANSITIVE, SYMMETRIC, INVERSE)  -- legacy syntax
# ============================================================================


@dataclass(frozen=True)
class TransitiveDeclaration:
    """``TRANSITIVE( iri )``."""

    predicate: IRI

    def __str__(self) -> str:
        return f"TRANSITIVE({self.predicate})"


@dataclass(frozen=True)
class SymmetricDeclaration:
    """``( iri ) SYMMETRIC`` (postfix form)."""

    predicate: IRI

    def __str__(self) -> str:
        return f"({self.predicate}) SYMMETRIC"


@dataclass(frozen=True)
class InverseDeclaration:
    """``INVERSE( iri, iri )``."""

    predicate1: IRI
    predicate2: IRI

    def __str__(self) -> str:
        return f"INVERSE({self.predicate1}, {self.predicate2})"


Declaration = Union[TransitiveDeclaration, SymmetricDeclaration, InverseDeclaration]


@dataclass
class Prologue:
    """
    Prologue declarations (BASE, PREFIX, VERSION, IMPORTS).

    Grammar [4]-[5]. May be interspersed between rules/data blocks.
    """

    base: Optional[IRI] = None
    prefixes: dict = field(default_factory=dict)
    version: Optional[str] = None
    imports: List[IRI] = field(default_factory=list)


@dataclass
class RuleSet:
    """
    A rule set is a collection of zero or more rules, zero or more data blocks,
    and zero or more rule imports. A *resolved rule set* is a rule set whose
    imports have been resolved away (``is_resolved`` is True).

    Grammar [1] RuleSet.
    """

    prologue: Prologue
    rules: List[Rule]
    data_blocks: List[DataBlock]
    declarations: List["Declaration"] = field(default_factory=list)
    targeted_rules: List["TargetedRule"] = field(default_factory=list)

    # Stratification metadata (computed during analysis)
    layers: Optional[List[List[Rule]]] = None
    source: str | None = None
    extensions: bool = False
    legacy: bool = False

    @property
    def imports(self) -> List[IRI]:
        """Rule imports (a first-class rule-set collection, stored on the prologue)."""
        return self.prologue.imports

    @property
    def is_resolved(self) -> bool:
        """A resolved rule set has no imports."""
        return not self.prologue.imports

    def __str__(self) -> str:
        parts = []
        if self.prologue.base:
            parts.append(f"BASE {self.prologue.base}")
        for prefix, iri in self.prologue.prefixes.items():
            parts.append(f"PREFIX {prefix}: {iri}")
        for data in self.data_blocks:
            parts.append(str(data))
        for rule in self.rules:
            parts.append(str(rule))
        return "\n".join(parts)


# ============================================================================
# Well-formedness Validation  (spec section #wellformed)
# ============================================================================


class WellFormednessError(Exception):
    """Raised when a rule or rule set violates well-formedness conditions."""

    pass


def _variables_in_term(term: object) -> set:
    """Collect variables occurring in an RDF term (including triple terms)."""
    if isinstance(term, Variable):
        return {term}
    if isinstance(term, TripleTerm):
        return (
            _variables_in_term(term.subject)
            | _variables_in_term(term.predicate)
            | _variables_in_term(term.object)
        )
    return set()


def _variables_in_pattern(pattern: Union[TriplePattern, TripleTemplate]) -> set:
    """Collect variables occurring in a triple pattern/template (all positions)."""
    result: set = set()
    result |= _variables_in_term(pattern.subject)
    if isinstance(pattern.predicate, Variable):
        result.add(pattern.predicate)
    result |= _variables_in_term(pattern.object)
    return result


def _extract_variables_from_expression(expr: Expression) -> set:
    """Extract all variables from an expression recursively."""
    if isinstance(expr, Variable):
        return {expr}
    if isinstance(expr, TripleTerm):
        return _variables_in_term(expr)
    if isinstance(expr, (IRI, Literal, BlankNode)):
        return set()
    if isinstance(expr, BinaryOp):
        return _extract_variables_from_expression(expr.left) | _extract_variables_from_expression(
            expr.right
        )
    if isinstance(expr, UnaryOp):
        return _extract_variables_from_expression(expr.operand)
    if isinstance(expr, (FunctionCall, BuiltInCall)):
        result: set = set()
        for arg in expr.arguments:
            result |= _extract_variables_from_expression(arg)
        return result
    return set()


def _blank_nodes(term: object) -> set[BlankNode]:
    if isinstance(term, BlankNode):
        return {term}
    if isinstance(term, TripleTerm):
        return _blank_nodes(term.subject) | _blank_nodes(term.object)
    return set()


def _check_well_formed_sequence(
    elements: Iterable[RuleBodyElement],
    scope: set[Variable],
    used: set[Variable],
    seen: set[BlankNode],
) -> set[Variable]:
    """§4.2. Inner bindings are reserved after leaving their pattern."""
    scope = scope.copy()
    block: set[BlankNode] = set()
    for element in elements:
        if isinstance(element, TriplePattern):
            nodes = _blank_nodes(element.subject) | _blank_nodes(element.object)
            if seen & nodes:
                raise WellFormednessError(
                    f"Blank node {next(iter(seen & nodes))} reused across blocks"
                )
            block.update(nodes)
            variables = _variables_in_pattern(element)
            if variables & used:
                raise WellFormednessError(f"Variable {next(iter(variables & used))} already in use")
            scope.update(variables)
            continue
        seen.update(block)
        block.clear()
        if isinstance(element, (ConditionExpression, Assignment)):
            undefined = _extract_variables_from_expression(element.expression) - scope
            if undefined:
                raise WellFormednessError(
                    f"Expression references undefined variable {next(iter(undefined))}"
                )
            if isinstance(element, Assignment):
                if element.variable in scope | used:
                    raise WellFormednessError(
                        f"Assignment variable {element.variable} is already defined"
                    )
                scope.add(element.variable)
        elif isinstance(element, NegationElement):
            local = _check_well_formed_sequence(element.body_patterns, scope, used.copy(), seen)
            used.update(local - scope)
        elif isinstance(element, GroupElement):
            keys = set(element.keys)
            local = _check_well_formed_sequence(
                element.pattern, scope & keys, used | (scope - keys), seen
            )
            if keys - local:
                raise WellFormednessError(f"Unbound group key {next(iter(keys-local))}")
            targets: set[Variable] = set()
            for agg in element.aggregations:
                arg = agg.function.argument
                if arg is not None and arg not in local:
                    raise WellFormednessError(f"Unbound aggregate argument {arg}")
                if agg.variable in scope | local | used | targets:
                    raise WellFormednessError(f"Aggregation variable {agg.variable} already in use")
                targets.add(agg.variable)
            used.update(local - keys)
            scope.update(keys | targets)
    seen.update(block)
    return scope


def validate_rule_well_formedness(rule: Rule, focus: Variable | None = None) -> None:
    try:
        scope = _check_well_formed_sequence(
            rule.body.elements, {focus} if focus else set(), set(), set()
        )
        for template in rule.head.templates:
            missing = _variables_in_pattern(template) - scope
            if missing:
                raise WellFormednessError(
                    f"Head template variable(s) not defined in body: {', '.join(sorted(map(str,missing)))}"
                )
    except WellFormednessError as exc:
        if rule.line:
            raise WellFormednessError(f"{rule.source or '<input>'}:{rule.line}: {exc}") from exc
        raise


def validate_rule_set_well_formedness(rule_set: RuleSet) -> None:
    for rule in rule_set.rules:
        validate_rule_well_formedness(rule)
    for target in rule_set.targeted_rules:
        validate_rule_well_formedness(target.rule, target.focus_var)
