"""RDF 1.2 terms and graph I/O at the RDFLib / Oxigraph boundary."""

from dataclasses import dataclass
from pathlib import Path

import pyoxigraph as ox
from rdflib import BNode, Graph, Literal, URIRef
from rdflib.compare import isomorphic
from rdflib.namespace import XSD, NamespaceManager
from rdflib.term import Node

DIR_LANG_STRING = URIRef("http://www.w3.org/1999/02/22-rdf-syntax-ns#dirLangString")


@dataclass(frozen=True, slots=True)
class DirectionalLiteral(Node):
    value: str
    language: str
    direction: str
    datatype = DIR_LANG_STRING

    def __post_init__(self) -> None:
        if self.direction not in ("rtl", "ltr") or not self.language:
            raise ValueError("Directional literals require a language and ltr or rtl")
        object.__setattr__(self, "language", self.language.lower())

    def __str__(self) -> str:
        return self.value

    def n3(self, namespace_manager: NamespaceManager | None = None) -> str:
        return str(to_ox(self))


@dataclass(frozen=True, slots=True)
class RDFTripleTerm(Node):
    subject: Node
    predicate: URIRef
    object: Node

    def __post_init__(self) -> None:
        if not isinstance(self.predicate, URIRef):
            raise ValueError("A triple term requires an IRI predicate")

    def n3(self, namespace_manager: NamespaceManager | None = None) -> str:
        return f"<<( {self.subject.n3()} {self.predicate.n3()} {self.object.n3()} )>>"

    def __str__(self) -> str:
        return self.n3()


type OxTerm = ox.NamedNode | ox.BlankNode | ox.Literal | ox.Triple


def from_ox(term: OxTerm) -> Node:
    if isinstance(term, ox.NamedNode):
        return URIRef(term.value)
    if isinstance(term, ox.BlankNode):
        return BNode(term.value)
    if isinstance(term, ox.Triple):
        return RDFTripleTerm(
            from_ox(term.subject), URIRef(term.predicate.value), from_ox(term.object)
        )
    if term.direction and term.language:
        return DirectionalLiteral(term.value, term.language, str(term.direction))
    datatype = (
        None
        if term.language or term.datatype.value == str(XSD.string)
        else URIRef(term.datatype.value)
    )
    return Literal(term.value, lang=term.language, datatype=datatype, normalize=False)


def to_ox(term: Node) -> OxTerm:
    if isinstance(term, URIRef):
        return ox.NamedNode(str(term))
    if isinstance(term, BNode):
        return ox.BlankNode(str(term))
    if isinstance(term, DirectionalLiteral):
        return ox.Literal(
            term.value, language=term.language, direction=ox.BaseDirection(term.direction)
        )
    if isinstance(term, Literal):
        if term.language:
            return ox.Literal(str(term), language=term.language)
        return ox.Literal(
            str(term), datatype=ox.NamedNode(str(term.datatype)) if term.datatype else None
        )
    if isinstance(term, RDFTripleTerm):
        return _triple(term.subject, term.predicate, term.object)
    raise TypeError(f"Unsupported RDF node {term!r}")


def _triple(s: Node, p: Node, o: Node) -> ox.Triple:
    subj = to_ox(s)
    if isinstance(subj, ox.Literal) or not isinstance(p, URIRef):
        raise ValueError("Cannot serialize an invalid RDF triple")
    return ox.Triple(subj, ox.NamedNode(str(p)), to_ox(o))


_FORMATS = {
    "ttl": ox.RdfFormat.TURTLE,
    "turtle": ox.RdfFormat.TURTLE,
    "nt": ox.RdfFormat.N_TRIPLES,
    "ntriples": ox.RdfFormat.N_TRIPLES,
    "trig": ox.RdfFormat.TRIG,
    "nquads": ox.RdfFormat.N_QUADS,
    "nq": ox.RdfFormat.N_QUADS,
}
_ALIASES = {"rdf": "xml", "jsonld": "json-ld", "json": "json-ld"}


def load_graph(
    path: str | Path | None = None,
    *,
    data: str | bytes | None = None,
    format: str | None = None,
    base_iri: str | None = None,
) -> Graph:
    """Load a file or an in-memory graph. Each document has fresh blank nodes."""
    if (data is None) == (path is None):
        raise ValueError("Supply exactly one of path and data")
    if path is not None:
        file = Path(path).resolve()
        base_iri = base_iri or file.as_uri()
        format = format or file.suffix[1:]
        data = file.read_bytes()
    fmt = (format or "turtle").lower()
    graph = Graph()
    if fmt not in _FORMATS:
        graph.parse(data=data, publicID=base_iri, format=_ALIASES.get(fmt, fmt))
        return graph
    parsed = ox.parse(
        input=data,
        format=_FORMATS[fmt],
        base_iri=base_iri,
        rename_blank_nodes=True,
        without_named_graphs=True,
    )
    for quad in parsed:
        graph.add((from_ox(quad.subject), from_ox(quad.predicate), from_ox(quad.object)))
    for prefix, ns in parsed.prefixes.items():
        graph.bind(prefix, URIRef(ns), replace=True)
    return graph


def serialize_graph(graph: Graph, format: str = "turtle") -> str:
    """Serialize a graph without dropping unsupported term information."""
    fmt = format.lower()
    special = any(
        isinstance(v, (DirectionalLiteral, RDFTripleTerm)) for triple in graph for v in triple
    )
    if not special:
        return graph.serialize(
            format=_ALIASES.get(fmt, {"ttl": "turtle", "ntriples": "nt"}.get(fmt, fmt))
        )
    if fmt not in _FORMATS:
        raise ValueError(f"Format {fmt} cannot represent RDF 1.2 terms")
    triples = (_triple(*t) for t in graph)
    result = ox.serialize(
        triples, format=_FORMATS[fmt], prefixes={str(k): str(v) for k, v in graph.namespaces()}
    )
    assert result is not None
    return result.decode("utf-8")


def _expanded(graph: Graph) -> Graph:
    # Reify every statement and every distinct triple term for the RDFLib
    # canonicalizer. Shared blank nodes must stay shared at every nesting depth.
    result = Graph()
    terms: dict[Node, BNode] = {}

    def expand(node: Node) -> Node:
        if isinstance(node, DirectionalLiteral):
            return Literal(node.n3(), datatype=DIR_LANG_STRING)
        if not isinstance(node, RDFTripleTerm):
            return node
        if node not in terms:
            terms[node] = statement(node.subject, node.predicate, node.object, "term")
        return terms[node]

    def statement(s: Node, p: Node, o: Node, kind: str) -> BNode:
        b = BNode()
        for role, v in zip(("s", "p", "o"), (s, p, o)):
            result.add((b, URIRef(f"urn:srl:{kind}:{role}"), expand(v)))
        return b

    for t in graph:
        statement(*t, "assertion")
    return result


def graphs_isomorphic(left: Graph, right: Graph) -> bool:
    if len(left) != len(right):
        return False
    if any(
        isinstance(n, (RDFTripleTerm, DirectionalLiteral))
        for g in (left, right)
        for t in g
        for n in t
    ):
        return isomorphic(_expanded(left), _expanded(right))
    return isomorphic(left, right)
