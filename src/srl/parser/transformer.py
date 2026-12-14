"""
Lark transformer converting the parse tree to AST nodes.

Maps the Lark parse tree (grammar.lark) to the AST nodes in srl.ast.nodes,
following the SPARQL 1.2 RL abstract syntax (11 December 2026).
"""

import re
import uuid
from dataclasses import dataclass, field
from typing import Callable, Dict, List, cast
from urllib.parse import urljoin

from lark import Token, Transformer, v_args
from lark.tree import Meta

from ..ast import Expression
from ..ast.nodes import (
    IRI,
    AggregateName,
    AggregationAssignment,
    AggregationFunction,
    Assignment,
    BinaryOp,
    BinaryOperator,
    BlankNode,
    BuiltInCall,
    ConditionExpression,
    DataBlock,
    Declaration,
    FunctionCall,
    GroupElement,
    InverseDeclaration,
    InversePath,
    Literal,
    NegationElement,
    PathSequence,
    Prologue,
    Rule,
    RuleBody,
    RuleHead,
    RuleSet,
    SymmetricDeclaration,
    TargetedRule,
    TransitiveDeclaration,
    TriplePattern,
    TripleTemplate,
    TripleTerm,
    UnaryOp,
    UnaryOperator,
    Variable,
    WellFormednessError,
)

RDF_TYPE = IRI("http://www.w3.org/1999/02/22-rdf-syntax-ns#type")
RDF_FIRST = IRI("http://www.w3.org/1999/02/22-rdf-syntax-ns#first")
RDF_REST = IRI("http://www.w3.org/1999/02/22-rdf-syntax-ns#rest")
RDF_NIL = IRI("http://www.w3.org/1999/02/22-rdf-syntax-ns#nil")
RDF_REIFIES = IRI("http://www.w3.org/1999/02/22-rdf-syntax-ns#reifies")


@dataclass
class _Node:
    """Transform-time carrier for RDF-1.2 desugaring.

    A term standing in the enclosing triple slot (``head``) plus the plain
    triples it drags along (``side``). NOT an AST node — mutable, transient,
    never frozen or exported; it only flows between transformer methods.

    Attributes:
        head: the RDF term occupying the enclosing subject/object slot
            (IRI / BlankNode / Variable / Literal / TripleTerm, or rdf:nil).
        side: already-desugared ``(subject, predicate, object)`` AST-term
            tuples emitted alongside the base triple.
        annotations: deferred annotation entries for an object, applied once
            the enclosing subject+predicate are known (see _expand_annotations).
    """

    head: object
    side: List[tuple] = field(default_factory=list)
    annotations: List[tuple] = field(default_factory=list)


def _unescape(value: str) -> str:
    def decode(match: re.Match[str]) -> str:
        escape = match[1]
        if escape.startswith(("u", "U")):
            code = int(escape[1:], 16)
            if 0xD800 <= code <= 0xDFFF or code > 0x10FFFF:
                raise ValueError("Invalid Unicode scalar")
            return chr(code)
        return dict(t="\t", n="\n", r="\r", f="\f", b="\b").get(escape, escape)

    return re.sub(r"\\(u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8}|.)", decode, value)


class SRLTransformer(Transformer):
    """Transform a Lark parse tree into an SRL AST."""

    def __init__(
        self, extensions: bool = False, source: str | None = None, context: Prologue | None = None
    ) -> None:
        super().__init__()
        self.source = source
        self.base = context.base if context else (IRI(source) if source else None)
        self.version = context.version if context else None
        self._prefixes = {k: v.value for k, v in context.prefixes.items()} if context else {}
        self.extensions = extensions
        # Monotonic counter for RDF-1.2 desugaring blank nodes.
        self._bnode_counter = 0
        # Bind the trivial built-in rules (name -> BuiltInCall(name, items)).
        for rule_name, bic_name in self._TRIVIAL_BUILTINS.items():
            setattr(self, rule_name, self._make_trivial_builtin(bic_name))

    def _fresh_bnode(self, kind: str = "b") -> BlankNode:
        """Mint a fresh blank node for RDF-1.2 desugaring.

        The label carries a per-mint UUID segment, so it is **globally unique**:
        distinct desugared nodes never collide, even across separately-parsed
        imported sources merged by :func:`resolve_imports` (which instantiate
        DATA blank nodes deterministically by label). The ``sx`` marker is
        purely for readability; uniqueness comes from the UUID, and because the
        label contains a random segment no realistic user-authored ``_:`` label
        collides with it. The engine re-mints a per-solution rdflib BNode keyed
        on the label at instantiation time.
        """
        self._bnode_counter += 1
        return BlankNode(label=f"sx{uuid.uuid4().hex}_{kind}{self._bnode_counter}")

    @staticmethod
    def _as_node(x: object) -> _Node:
        """Wrap a bare term as a side-effect-free ``_Node`` (idempotent)."""
        return x if isinstance(x, _Node) else _Node(head=x)

    def _make_trivial_builtin(self, bic_name: str) -> Callable[[list], BuiltInCall]:
        """Return a rule handler emitting ``BuiltInCall(bic_name, items)``."""

        def handler(items: list) -> BuiltInCall:
            return self._bic(bic_name, items)

        return handler

    # ------------------------------------------------------------------
    # Top-level structure
    # ------------------------------------------------------------------

    def rule_set(self, items: list) -> RuleSet:
        """[1] RuleSet ::= (Prologue1 | Rule | Data)*"""
        self._bnode_counter = 0
        prologue = Prologue(base=self.base)
        rules = []
        data_blocks = []
        declarations = []
        targeted_rules = []

        for item in items:
            if isinstance(item, tuple):
                self._apply_prologue_decl(prologue, item)
            elif isinstance(item, TargetedRule):
                targeted_rules.append(item)
            elif isinstance(item, Rule):
                rules.append(item)
            elif isinstance(item, DataBlock):
                data_blocks.append(item)
            elif isinstance(
                item, (TransitiveDeclaration, SymmetricDeclaration, InverseDeclaration)
            ):
                declarations.append(item)

        return RuleSet(
            prologue=prologue,
            rules=rules,
            data_blocks=data_blocks,
            declarations=declarations,
            targeted_rules=targeted_rules,
        )

    @staticmethod
    def _apply_prologue_decl(prologue: Prologue, item: tuple) -> None:
        decl_type, value = item
        if decl_type == "base":
            prologue.base = value
        elif decl_type == "prefix":
            prefix, iri = value
            prologue.prefixes[prefix] = iri
        elif decl_type == "version":
            prologue.version = value
        elif decl_type == "imports":
            prologue.imports.append(value)

    def prologue1(self, items: list) -> object:
        """[5] Prologue1 ::= BaseDecl | PrefixDecl | VersionDecl | ImportsDecl"""
        return items[0]

    def base_decl(self, items: list) -> object:
        self.base = items[0]
        return ("base", items[0])

    def prefix_decl(self, items: list) -> object:
        prefix_token = str(items[0]).rstrip(":")
        iri = items[1]
        iri_str = iri.value if isinstance(iri, IRI) else str(iri)
        self._prefixes[prefix_token] = iri_str
        return ("prefix", (prefix_token, IRI(iri_str)))

    def version_decl(self, items: list) -> object:
        self.version = items[0]
        return ("version", items[0])

    def version_specifier(self, items: list) -> str:
        # STRING_LITERAL1 | STRING_LITERAL2 token -> stripped string value.
        token = str(items[0])
        return _unescape(token[1:-1])

    def imports_decl(self, items: list) -> object:
        return ("imports", items[0])

    # ------------------------------------------------------------------
    # Rules and declarations
    # ------------------------------------------------------------------

    @v_args(meta=True)
    def rule(self, meta: Meta, items: list) -> object:
        item = items[0]
        rule = item.rule if isinstance(item, TargetedRule) else item
        if isinstance(rule, Rule):
            rule.line = meta.line
            rule.source = self.source
            rule.version = self.version
            rule.base = self.base
        """Normalize strict and legacy rules."""
        return items[0] if items else None

    def declaration(self, items: list) -> object:
        return items[0] if items else None

    def transitive_decl(self, items: list) -> TransitiveDeclaration:
        return TransitiveDeclaration(predicate=items[0])

    def symmetric_decl(self, items: list) -> SymmetricDeclaration:
        """Legacy '(' iri ')' 'SYMMETRIC' (postfix)"""
        return SymmetricDeclaration(predicate=items[0])

    def inverse_decl(self, items: list) -> InverseDeclaration:
        return InverseDeclaration(predicate1=items[0], predicate2=items[1])

    def for_clause(self, items: list) -> object:
        """Extension: 'FOR' Var 'IN' iri -> (marker, Variable, IRI)."""
        return ("for", items[0], items[1])

    @staticmethod
    def _is_for_clause(item: object) -> bool:
        return isinstance(item, tuple) and len(item) == 3 and item[0] == "for"

    def _extract_for_clause(self, items: list) -> tuple[tuple | None, list]:
        """Split an optional for-clause tuple out of the item list.

        Returns (for_clause_or_None, remaining_items).
        """
        for_clause = None
        rest = []
        for item in items:
            if for_clause is None and self._is_for_clause(item):
                for_clause = item
            else:
                rest.append(item)
        return for_clause, rest

    def _wrap_targeted(self, rule: Rule, for_clause: tuple) -> TargetedRule:
        """Wrap ``rule`` in a TargetedRule using the parsed for-clause."""
        _, focus_var, shape = for_clause
        return TargetedRule(
            rule=rule,
            focus_var=focus_var,
            shape=shape,
            direction="rule-to-shape",
        )

    def rule1(self, items: list) -> Rule | TargetedRule:
        ground = any(isinstance(x, Token) and x.type == "GROUND" for x in items)
        items = [x for x in items if not isinstance(x, Token)]
        """[11] Rule ::= 'RULE' iri? HeadTemplate 'WHERE' 'GROUND'? BodyPattern"""
        for_clause, rest = self._extract_for_clause(items)
        # Remaining items are [iri?, head, body].
        if len(rest) == 3:
            rule_iri, head, body = rest
        else:
            rule_iri, (head, body) = None, rest
        rule = Rule(head=head, body=body, iri=rule_iri, evalground=ground)
        if for_clause is not None:
            return self._wrap_targeted(rule, for_clause)
        return rule

    def rule2(self, items: list) -> Rule | TargetedRule:
        """Legacy Rule2 ::= 'IF' BodyPattern 'THEN' iri? for_clause? HeadTemplate"""
        for_clause, rest = self._extract_for_clause(items)
        # Remaining items are [body, iri?, head].
        if len(rest) == 3:
            body, rule_iri, head = rest
        else:
            body, head = rest
            rule_iri = None
        rule = Rule(head=head, body=body, iri=rule_iri)
        if for_clause is not None:
            return self._wrap_targeted(rule, for_clause)
        return rule

    def head_template(self, items: list) -> RuleHead:
        """[13] HeadTemplate ::= '{' TriplesBlockTemplate? '}'"""
        templates = items[0] if items else []
        return RuleHead(templates=templates)

    def body_pattern(self, items: list) -> RuleBody:
        """[14] BodyPattern ::= '{' BodyTriplesBlock? (BodyNotTriples '.'? BodyTriplesBlock?)* '}'"""
        return RuleBody(elements=self._flatten(items))

    def data(self, items: list) -> DataBlock:
        """[12] Data ::= 'DATA' '{' DataTriplesBlock? '}'"""
        triples = items[0] if items else []
        return DataBlock(triples=triples, version=self.version)

    @staticmethod
    def _flatten(items: list) -> list:
        out = []
        for item in items:
            if item is None:
                continue
            if isinstance(item, list):
                out.extend(item)
            else:
                out.append(item)
        return out

    # ------------------------------------------------------------------
    # Body elements
    # ------------------------------------------------------------------

    def body_not_triples(self, items: list) -> object:
        return items[0]

    def body_basic_not_triples(self, items: list) -> object:
        return items[0]

    def body_basic(self, items: list) -> object:
        """[19] NegationPattern -> flat list of triple patterns + filters"""
        return self._flatten(items)

    def filter(self, items: list) -> ConditionExpression:
        return ConditionExpression(expression=items[0])

    def constraint(self, items: list) -> object:
        return items[0]

    def negation(self, items: list) -> NegationElement:
        return NegationElement(items[-1], evalground=len(items) == 2)

    def group_pattern(self, items: list) -> tuple:
        return tuple(self._flatten(items))

    def list_vars(self, items: list[Variable]) -> tuple[Variable, ...]:
        return tuple(items)

    def aggregation_assignments(
        self, items: list[AggregationAssignment]
    ) -> tuple[AggregationAssignment, ...]:
        return tuple(items)

    def aggregation_assignment(self, items: list) -> AggregationAssignment:
        return AggregationAssignment(items[0], items[-1])

    def aggregation_function(self, items: list) -> AggregationFunction:
        arg = items[-1] if isinstance(items[-1], Variable) else None
        return AggregationFunction(AggregateName(str(items[0]).upper()), arg, len(items) == 3)

    def group_aggregate(self, items: list) -> GroupElement:
        return GroupElement(
            items[0] if len(items) == 3 else (),
            items[-2],
            () if isinstance(items[-1], Token) else items[-1],
        )

    def assignment(self, items: list) -> Assignment:
        """[21] Assignment ::= 'SET' '(' Var ':=' Expression ')'"""
        # Drop the ASSIGN_OP (':=') token if the lexer kept it in the tree.
        parts = [i for i in items if not (isinstance(i, Token) and i.type == "ASSIGN_OP")]
        var, expr = parts
        return Assignment(variable=var, expression=expr)

    # ------------------------------------------------------------------
    # Data family (ground triples: no variables, no paths)
    # ------------------------------------------------------------------

    def data_triples_block(self, items: list) -> object:
        return self._flatten_triples(items, TripleTemplate)

    def triples_same_subject_data(self, items: list) -> object:
        return self._emit_same_subject(items, TripleTemplate)

    def property_list_not_empty_data(self, items: list) -> object:
        return self._pairs(items)

    def verb_data(self, items: list) -> object:
        """[34] VerbData ::= iri | 'a'"""
        if items and isinstance(items[0], Token) and items[0].type == "TYPE_A":
            return RDF_TYPE
        return items[0]

    def object_list_data(self, items: list) -> object:
        return list(items)

    def object_data(self, items: list) -> object:
        return self._object_with_annotations(items)

    def graph_node_data(self, items: list) -> object:
        return items[0]

    def rdf_term_data(self, items: list) -> object:
        return self._nil_or_first(items)

    def triple_term_data(self, items: list) -> TripleTerm:
        return self._triple_term(items)

    def triple_term_subject_data(self, items: list) -> object:
        return items[0]

    def triple_term_object_data(self, items: list) -> object:
        return items[0]

    # ------------------------------------------------------------------
    # Template family (rule heads: variables, no paths)
    # ------------------------------------------------------------------

    def triples_block_template(self, items: list) -> object:
        return self._flatten_triples(items, TripleTemplate)

    def triples_same_subject_template(self, items: list) -> object:
        return self._emit_same_subject(items, TripleTemplate)

    def property_list_not_empty_template(self, items: list) -> object:
        return self._pairs(items)

    def object_list_template(self, items: list) -> object:
        return list(items)

    def object_template(self, items: list) -> object:
        return self._object_with_annotations(items)

    def graph_node_template(self, items: list) -> object:
        return items[0]

    # ------------------------------------------------------------------
    # Pattern family (rule bodies: variables AND paths)
    # ------------------------------------------------------------------

    def body_triples_block(self, items: list) -> object:
        return items[0] if items else []

    def triples_block_pattern(self, items: list) -> object:
        return self._flatten_triples(items, TriplePattern)

    def triples_same_subject_pattern(self, items: list) -> object:
        return self._emit_same_subject(items, TriplePattern)

    def property_list_not_empty_pattern(self, items: list) -> object:
        return self._pairs(items)

    def object_list_pattern(self, items: list) -> object:
        return list(items)

    def object_pattern(self, items: list) -> object:
        return self._object_with_annotations(items)

    def graph_node_pattern(self, items: list) -> object:
        return items[0]

    def verb(self, items: list) -> object:
        """[88] Verb ::= VarOrIri | 'a'"""
        if items and isinstance(items[0], Token) and items[0].type == "TYPE_A":
            return RDF_TYPE
        return items[0]

    def verb_path(self, items: list) -> object:
        return items[0] if items else None

    def verb_simple(self, items: list) -> object:
        return items[0] if items else None

    # ------------------------------------------------------------------
    # Triple terms (shared template/pattern positions)
    # ------------------------------------------------------------------

    def triple_term(self, items: list) -> TripleTerm:
        return self._triple_term(items)

    def triple_term_subject(self, items: list) -> object:
        return items[0]

    def triple_term_object(self, items: list) -> object:
        return items[0]

    def expr_triple_term(self, items: list) -> TripleTerm:
        return self._triple_term(items)

    def expr_triple_term_subject(self, items: list) -> object:
        return items[0]

    def expr_triple_term_object(self, items: list) -> object:
        return items[0]

    # ------------------------------------------------------------------
    # RDF 1.2 constructs (desugared to plain triples; §7 constructors)
    # Each method is family-agnostic — heads and side-triples are plain AST
    # terms/tuples, so one implementation serves data / template / pattern.
    # ------------------------------------------------------------------

    def _make_collection(self, elem_nodes: list) -> _Node:
        """[42]/[64]/[78] ``( e1 .. en )`` -> rdf:first/rdf:rest/rdf:nil chain.

        Head is the first fresh blank node; the empty ``()`` never reaches here
        (it lexes as NIL -> rdf:nil).
        """
        elem_nodes = [self._as_node(e) for e in elem_nodes]
        if not elem_nodes:
            return _Node(head=RDF_NIL)
        bnodes = [self._fresh_bnode("c") for _ in elem_nodes]
        side: List[tuple] = []
        for i, (b, e) in enumerate(zip(bnodes, elem_nodes)):
            side += e.side
            side.append((b, RDF_FIRST, e.head))
            rest = bnodes[i + 1] if i + 1 < len(bnodes) else RDF_NIL
            side.append((b, RDF_REST, rest))
        return _Node(head=bnodes[0], side=side)

    def collection_data(self, items: list) -> _Node:
        return self._make_collection(items)

    collection_template = collection_data
    collection_pattern = collection_data

    def triples_node_data(self, items: list) -> object:
        """[38]/[60]/[74] pass through the collection / bnode-list ``_Node``."""
        return items[0]

    triples_node_template = triples_node_data
    triples_node_pattern = triples_node_data

    def property_list_data(self, items: list) -> object:
        """[32]/[55]/[70] optional property list -> pairs (or empty)."""
        return items[0] if items and items[0] is not None else []

    property_list_template = property_list_data
    property_list_pattern = property_list_data

    def _make_bnode_property_list(self, pairs: list) -> _Node:
        """[41]/[63]/[77] ``[ p o ; ... ]`` -> fresh bnode subject + its triples.

        The empty ``[]`` never reaches here (it lexes as ANON).
        """
        b = self._fresh_bnode("bpl")
        side: List[tuple] = []
        for pred, obj in pairs:
            obj_node = self._as_node(obj)
            side += obj_node.side
            side.append((b, pred, obj_node.head))
            side += self._expand_annotations(b, pred, obj_node.head, obj_node.annotations)
        return _Node(head=b, side=side)

    def blank_node_property_list_data(self, items: list) -> _Node:
        return self._make_bnode_property_list(items[0])

    blank_node_property_list_template = blank_node_property_list_data
    blank_node_property_list_pattern = blank_node_property_list_data

    def reifier(self, items: list) -> object:
        """[80]/[43] ``~ id?`` -> ('reifier', reifier_id | None)."""
        return ("reifier", items[0] if items else None)

    reifier_data = reifier

    def reifier_id(self, items: list) -> object:
        """[81]/[44] the reifier IRI / blank node / (pattern-only) Var."""
        return items[0]

    reifier_id_data = reifier_id

    def _reifier_head(self, reifier: tuple | None) -> object:
        """The reifier term: the given id, else a fresh blank node."""
        if reifier is not None and reifier[1] is not None:
            return reifier[1]
        return self._fresh_bnode("r")

    def _make_reified_triple(self, items: list) -> _Node:
        """[82]/[46] ``<< s p o ~x? >>`` as a term.

        Does NOT assert the base triple; emits ``reifier rdf:reifies
        <<( s p o )>>``. Head is the reifier (fresh bnode when no ``~id``).
        """
        subj = self._as_node(items[0])
        obj = self._as_node(items[2])
        reifier = items[3] if len(items) > 3 else None
        r = self._reifier_head(reifier)
        tt = self._triple_term([subj.head, items[1], obj.head])
        side = list(subj.side) + list(obj.side) + [(r, RDF_REIFIES, tt)]
        return _Node(head=r, side=side)

    def reified_triple(self, items: list) -> _Node:
        return self._make_reified_triple(items)

    reified_triple_data = reified_triple

    def reified_triple_subject(self, items: list) -> object:
        return items[0]

    reified_triple_object = reified_triple_subject
    reified_triple_subject_data = reified_triple_subject
    reified_triple_object_data = reified_triple_subject

    def reified_triple_block_data(self, items: list) -> object:
        """[45]/[65]/[68] ``<< s p o >> :q :z``: the reifier is the subject of
        a further property list. Returns ``[subject_node, pairs]`` in the shape
        ``triples_same_subject_*`` expects (base still NOT asserted)."""
        node = self._as_node(items[0])
        pairs = items[1] if len(items) > 1 else []
        return [node, pairs]

    reified_triple_block_template = reified_triple_block_data
    reified_triple_block_pattern = reified_triple_block_data

    def annotation_data(self, items: list) -> object:
        """[41]/[63]/[77] ordered annotation list on an object.

        Entries are ('reifier', id | None) and ('block', pairs), applied by
        ``_expand_annotations`` once the enclosing (s, p, o) is known.
        """
        return list(items)

    annotation_template = annotation_data
    annotation_pattern = annotation_data

    def annotation_block_data(self, items: list) -> object:
        """[42]/[64]/[78] ``{| p o ; ... |}`` -> ('block', pairs)."""
        return ("block", items[0])

    annotation_block_template = annotation_block_data
    annotation_block_pattern = annotation_block_data

    # ------------------------------------------------------------------
    # Property paths
    # ------------------------------------------------------------------

    def path(self, items: list) -> object:
        return items[0]

    def path_sequence(self, items: list) -> object:
        if not items:
            return None
        if len(items) == 1:
            return items[0]
        return PathSequence(elements=list(items))

    def path_elt_or_inverse(self, items: list) -> object:
        if len(items) == 2:
            first = items[0]
            if isinstance(first, Token) and str(first) == "^":
                return InversePath(path=items[1])
        return items[0]

    def path_elt(self, items: list) -> object:
        """[93] PathElt ::= iri | 'a' | '(' Path ')'"""
        if items and isinstance(items[0], Token) and items[0].type == "TYPE_A":
            return RDF_TYPE
        return items[0]

    # ------------------------------------------------------------------
    # Terms
    # ------------------------------------------------------------------

    def var_or_rdf_term(self, items: list) -> object:
        return self._nil_or_first(items)

    def var_or_iri(self, items: list) -> object:
        return items[0]

    def var(self, items: list) -> Variable:
        token = items[0]
        return Variable(name=str(token)[1:])  # strip ? or $

    def iri(self, items: list[IRI]) -> IRI:
        return items[0]

    def prefixed_name(self, items: list[Token]) -> IRI:
        prefix, local = str(items[0]).split(":", 1)
        if prefix not in self._prefixes:
            raise ValueError(f"Undeclared prefix {prefix}:")
        return IRI(self._prefixes[prefix] + _unescape(local))

    def rdf_literal(self, items: list) -> Literal:
        value = items[0]
        if len(items) > 1:
            modifier = items[1]
            if isinstance(modifier, str) and modifier.startswith("@"):
                lang, sep, direction = modifier[1:].partition("--")
                if sep and direction not in ("ltr", "rtl"):
                    raise ValueError("Invalid base direction")
                return Literal(value=value, language=lang, direction=direction or None)
            if isinstance(modifier, IRI):
                return Literal(value=value, datatype=modifier)
        return Literal(value=value)

    def string(self, items: list) -> str:
        token = str(items[0])
        if token.startswith('"""') or token.startswith("'''"):
            return _unescape(token[3:-3])
        return _unescape(token[1:-1])

    def numeric_literal(self, items: list) -> object:
        return items[0]

    def numeric_literal_unsigned(self, items: list) -> Literal:
        return self._numeric(str(items[0]))

    def numeric_literal_positive(self, items: list) -> Literal:
        return self._numeric(str(items[0]))

    def numeric_literal_negative(self, items: list) -> Literal:
        return self._numeric(str(items[0]))

    @staticmethod
    def _numeric(value: str) -> Literal:
        if "e" in value.lower():
            dt = "http://www.w3.org/2001/XMLSchema#double"
        elif "." in value:
            dt = "http://www.w3.org/2001/XMLSchema#decimal"
        else:
            dt = "http://www.w3.org/2001/XMLSchema#integer"
        return Literal(value=value, datatype=IRI(dt))

    def boolean_literal(self, items: list) -> Literal:
        value = str(items[0]).lower() if items else "true"
        return Literal(value=value, datatype=IRI("http://www.w3.org/2001/XMLSchema#boolean"))

    def blank_node(self, items: list) -> BlankNode:
        token = str(items[0])
        if token.startswith("_:"):
            return BlankNode(label=token[2:])
        return BlankNode(label=f"anon_{uuid.uuid4().hex[:8]}")

    # ------------------------------------------------------------------
    # Expressions
    # ------------------------------------------------------------------

    def expression(self, items: list) -> object:
        return items[0]

    def conditional_or_expression(self, items: list) -> object:
        return self._left_assoc_named(items, BinaryOperator.OR)

    def conditional_and_expression(self, items: list) -> object:
        return self._left_assoc_named(items, BinaryOperator.AND)

    @staticmethod
    def _left_assoc_named(items: list, op: BinaryOperator) -> Expression:
        if len(items) == 1:
            return cast(Expression, items[0])
        result: Expression = items[0]
        i = 1
        while i < len(items):
            result = BinaryOp(operator=op, left=result, right=items[i + 1])
            i += 2
        return result

    def value_logical(self, items: list) -> object:
        return items[0]

    def relational_expression(self, items: list) -> object:
        if len(items) == 1:
            return items[0]
        left = items[0]
        if len(items) == 3:
            op_token = str(items[1])
            right = items[2]
            if op_token.upper() == "IN":
                exprs = right if isinstance(right, list) else [right]
                return BuiltInCall(function_name="IN", arguments=[left, *exprs])
            op_map = {
                "=": BinaryOperator.EQ,
                "!=": BinaryOperator.NE,
                "<": BinaryOperator.LT,
                ">": BinaryOperator.GT,
                "<=": BinaryOperator.LE,
                ">=": BinaryOperator.GE,
            }
            operator = op_map.get(op_token)
            if operator is None:
                return left
            return BinaryOp(operator=operator, left=left, right=right)
        if len(items) == 4:
            not_kw = str(items[1]).upper()
            in_kw = str(items[2]).upper()
            expr_list = items[3]
            if not_kw == "NOT" and in_kw == "IN":
                exprs = expr_list if isinstance(expr_list, list) else [expr_list]
                in_call = BuiltInCall(function_name="IN", arguments=[left, *exprs])
                return UnaryOp(operator=UnaryOperator.NOT, operand=in_call)
        return left

    def numeric_expression(self, items: list) -> object:
        return items[0]

    def signed_product(self, items: list) -> tuple[str, object]:
        first = items[0].value
        items[0] = self._numeric(first[1:])
        return first[0], self.multiplicative_expression(items)

    def additive_expression(self, items: list) -> object:
        items = [part for i in items for part in (i if isinstance(i, tuple) else (i,))]
        if len(items) == 1:
            return items[0]
        result = items[0]
        i = 1
        while i + 1 < len(items):
            op_token = str(items[i])
            right = items[i + 1]
            operator = BinaryOperator.ADD if op_token == "+" else BinaryOperator.SUB
            result = BinaryOp(operator=operator, left=result, right=right)
            i += 2
        return result

    def multiplicative_expression(self, items: list) -> object:
        if len(items) == 1:
            return items[0]
        result = items[0]
        i = 1
        while i + 1 < len(items):
            op_token = str(items[i])
            right = items[i + 1]
            operator = BinaryOperator.MUL if op_token == "*" else BinaryOperator.DIV
            result = BinaryOp(operator=operator, left=result, right=right)
            i += 2
        return result

    def unary_expression(self, items: list) -> object:
        if len(items) == 1:
            return items[0]
        op_token = str(items[0])
        operand = items[1]
        op_map = {
            "!": UnaryOperator.NOT,
            "+": UnaryOperator.PLUS,
            "-": UnaryOperator.MINUS,
        }
        return UnaryOp(operator=op_map[op_token], operand=operand)

    def primary_expression(self, items: list) -> object:
        return items[0]

    def bracketted_expression(self, items: list) -> object:
        return items[0]

    def built_in_call(self, items: list) -> object:
        return items[0]

    def iri_or_function(self, items: list) -> object:
        """[121] iriOrFunction ::= iri ArgList?"""
        function_iri = items[0]
        if len(items) > 1:
            args = items[1] if isinstance(items[1], list) else [items[1]]
            return FunctionCall(function=function_iri, arguments=args)
        return function_iri

    def function_call(self, items: list) -> FunctionCall:
        """[118] FunctionCall ::= iri ArgList"""
        function_iri = items[0]
        args = items[1] if len(items) > 1 else []
        return FunctionCall(function=function_iri, arguments=args)

    def arg_list(self, items: list) -> object:
        if len(items) == 1 and isinstance(items[0], Token) and items[0].type == "NIL":
            return []
        return list(items) if items else []

    def expression_list(self, items: list) -> object:
        if len(items) == 1 and isinstance(items[0], Token) and items[0].type == "NIL":
            return []
        return list(items) if items else []

    # ------------------------------------------------------------------
    # Built-in function builders (spec [126] only)
    # ------------------------------------------------------------------

    def _bic(self, name: str, items: list) -> BuiltInCall:
        return BuiltInCall(function_name=name, arguments=list(items))

    # Trivial built-in rules: grammar-rule name -> emitted BuiltInCall name.
    # These map a parse-tree node straight to ``BuiltInCall(name, items)`` with
    # no extra logic. The transformer methods are generated in ``__init__`` via
    # ``setattr``. Rules needing real logic (bnode/concat/now/uuid/struuid) keep
    # their own methods below.
    _TRIVIAL_BUILTINS: Dict[str, str] = {
        "builtin_str": "STR",
        "builtin_lang": "LANG",
        "builtin_langmatches": "LANGMATCHES",
        "builtin_langdir": "LANGDIR",
        "builtin_datatype": "DATATYPE",
        "builtin_iri": "IRI",
        "builtin_uri": "URI",
        "builtin_abs": "ABS",
        "builtin_ceil": "CEIL",
        "builtin_floor": "FLOOR",
        "builtin_round": "ROUND",
        "builtin_substr": "SUBSTR",
        "builtin_strlen": "STRLEN",
        "builtin_replace": "REPLACE",
        "builtin_ucase": "UCASE",
        "builtin_lcase": "LCASE",
        "builtin_encode_for_uri": "ENCODE_FOR_URI",
        "builtin_contains": "CONTAINS",
        "builtin_strstarts": "STRSTARTS",
        "builtin_strends": "STRENDS",
        "builtin_strbefore": "STRBEFORE",
        "builtin_strafter": "STRAFTER",
        "builtin_year": "YEAR",
        "builtin_month": "MONTH",
        "builtin_day": "DAY",
        "builtin_hours": "HOURS",
        "builtin_minutes": "MINUTES",
        "builtin_seconds": "SECONDS",
        "builtin_timezone": "TIMEZONE",
        "builtin_tz": "TZ",
        "builtin_if": "IF",
        "builtin_strlang": "STRLANG",
        "builtin_strlangdir": "STRLANGDIR",
        "builtin_strdt": "STRDT",
        "builtin_sameterm": "sameTerm",
        "builtin_isiri": "isIRI",
        "builtin_isuri": "isURI",
        "builtin_isblank": "isBLANK",
        "builtin_isliteral": "isLITERAL",
        "builtin_isnumeric": "isNUMERIC",
        "builtin_haslang": "hasLANG",
        "builtin_haslangdir": "hasLANGDIR",
        "builtin_regex": "REGEX",
        "builtin_istriple": "isTRIPLE",
        "builtin_triple": "TRIPLE",
        "builtin_subject": "SUBJECT",
        "builtin_predicate": "PREDICATE",
        "builtin_object": "OBJECT",
    }

    def builtin_bnode(self, items: list) -> BuiltInCall:
        # BNODE ( expr ) | BNODE NIL  ->  drop NIL token to an empty arg list.
        args = [i for i in items if not (isinstance(i, Token) and i.type == "NIL")]
        return self._bic("BNODE", args)

    def builtin_concat(self, items: list) -> BuiltInCall:
        if len(items) == 1 and isinstance(items[0], list):
            items = items[0]
        return self._bic("CONCAT", items)

    def builtin_now(self, items: list) -> BuiltInCall:
        return self._bic("NOW", [])

    def builtin_uuid(self, items: list) -> BuiltInCall:
        return self._bic("UUID", [])

    def builtin_struuid(self, items: list) -> BuiltInCall:
        return self._bic("STRUUID", [])

    # ------------------------------------------------------------------
    # Shared helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _nil_or_first(items: list) -> object:
        if items and isinstance(items[0], Token) and items[0].type == "NIL":
            return RDF_NIL
        return items[0]

    def _emit_same_subject(self, items: list, kind: type) -> list:
        """Build the base triples for one subject, hoisting carrier side-triples.

        ``kind`` is ``TripleTemplate`` (data/template families) or
        ``TriplePattern`` (pattern family). ``items`` is ``[subject, pairs]``
        where ``subject`` may be a bare term or a ``_Node`` (collection /
        blank-node list / reified-triple subject) and ``pairs`` is the
        ``(predicate, object)`` list from ``_pairs`` (objects may be ``_Node``s
        carrying side-triples and annotations).
        """
        # The ReifiedTripleBlock alternative ([45]/[65]/[68]) reduces to a single
        # child ``[subject_node, pairs]``; unwrap it to the two-item shape. The
        # other alternatives always yield a non-list ``items[0]``.
        if len(items) == 1 and isinstance(items[0], list):
            items = items[0]
        subj_node = self._as_node(items[0])
        subject = subj_node.head
        triples = [kind(subject=s, predicate=p, object=o) for (s, p, o) in subj_node.side]
        pairs = items[1] if len(items) > 1 else []
        for pred, obj in pairs:
            obj_node = self._as_node(obj)
            # A reified triple's predicate must be an IRI or Variable (spec
            # productions [82]-[87]; TripleTerm invariant). Annotating an object
            # reached by a property path would reify `<<( s <path> o )>>`, which
            # is ill-formed — the sibling `<< s <path> o >>` forms reject paths
            # too, so reject the annotation form here for consistency.
            if obj_node.annotations and isinstance(pred, (InversePath, PathSequence)):
                raise WellFormednessError(
                    "Cannot reify/annotate a triple whose predicate is a property "
                    "path; a reified triple term requires an IRI or variable predicate."
                )
            triples += [kind(subject=s, predicate=p, object=o) for (s, p, o) in obj_node.side]
            triples.append(kind(subject=subject, predicate=pred, object=obj_node.head))
            triples += [
                kind(subject=s, predicate=p, object=o)
                for (s, p, o) in self._expand_annotations(
                    subject, pred, obj_node.head, obj_node.annotations
                )
            ]
        return triples

    def _object_with_annotations(self, items: list) -> _Node:
        """``ObjectData/Template/Pattern ::= GraphNode Annotation``.

        Wrap the graph node as a ``_Node`` and attach its (possibly empty)
        annotation list so ``_emit_same_subject`` can expand it once the
        enclosing subject+predicate are known.
        """
        node = self._as_node(items[0])
        # object_* always reduces to [graph_node, annotation_list]; the list is
        # empty when there are no annotations.
        if items[1]:
            node.annotations.extend(items[1])
        return node

    def _expand_annotations(self, s: object, p: object, o: object, annotations: list) -> list:
        """Expand an object's RDF-1.2 annotation list to side-triple tuples.

        The base triple ``(s, p, o)`` is asserted by the caller. Per RDF 1.2
        Turtle §7, the list ``(reifier | annotationBlock)*`` is processed
        left-to-right with a ``pending`` reifier:

          * ``~x?``: reifier = ``x`` (else fresh); emit
            ``reifier rdf:reifies <<( s p o )>>``; remember it as ``pending``.
          * ``{| pol |}``: reuse ``pending`` if set (consuming it), else mint a
            fresh reifier and emit its ``rdf:reifies``; then emit ``pol`` with
            the reifier as subject (recursing into each object's own side and
            annotations).
        """
        # (s, p, o) is fixed for this frame, so the reified triple term is too.
        tt = self._triple_term([s, p, o])
        out: List[tuple] = []
        pending = None
        for entry in annotations:
            if entry[0] == "reifier":
                r = self._reifier_head(entry)
                out.append((r, RDF_REIFIES, tt))
                pending = r
            else:  # ('block', pairs)
                if pending is not None:
                    r, pending = pending, None
                else:
                    r = self._fresh_bnode("r")
                    out.append((r, RDF_REIFIES, tt))
                for bp, bo in entry[1]:
                    bo_node = self._as_node(bo)
                    out += bo_node.side
                    out.append((r, bp, bo_node.head))
                    out += self._expand_annotations(r, bp, bo_node.head, bo_node.annotations)
        return out

    @staticmethod
    def _pairs(items: list) -> list:
        """Turn [verb, objlist, verb, objlist, ...] into (predicate, object) pairs."""
        pairs = []
        i = 0
        while i < len(items):
            verb = items[i]
            i += 1
            if i < len(items):
                objects = items[i]
                i += 1
                if isinstance(objects, list):
                    for obj in objects:
                        pairs.append((verb, obj))
                else:
                    pairs.append((verb, objects))
        return pairs

    @staticmethod
    def _triple_term(items: list) -> TripleTerm:
        """Build a TripleTerm from a [subject, predicate, object] item list.
        Shared by the data, template/pattern, and expression triple-term rules."""
        subj, verb, obj = items
        return TripleTerm(subject=subj, predicate=verb, object=obj)

    @staticmethod
    def _flatten_triples(items: list, kind: type) -> list:
        triples = []
        for item in items:
            if isinstance(item, list):
                triples.extend(item)
            elif isinstance(item, kind):
                triples.append(item)
        return triples

    # ------------------------------------------------------------------
    # Terminal pass-throughs
    # ------------------------------------------------------------------

    def IRIREF(self, token: Token) -> IRI:
        value = _unescape(str(token)[1:-1])
        if self.base:
            iri = urljoin(self.base.value, value)
            if value.endswith("#") and not iri.endswith("#"):
                iri += "#"
            return IRI(iri)
        return IRI(value)

    def TRUE(self, token: Token) -> Token:
        return token

    def FALSE(self, token: Token) -> Token:
        return token
