"""
RDF infrastructure for SPARQL 1.2 RL.

This module provides wrappers and utilities for working with RDF graphs
using rdflib as the underlying implementation.
"""

from . import vocab
from .namespace import NamespaceManager
from .nodes import BlankNode, IRINode, LiteralNode, RDFNode
from .reader import RDFSyntaxError, parse_rdf_file, parse_rdf_rule_set
from .writer import serialize, to_rdf_graph

__all__ = [
    "NamespaceManager",
    "IRINode",
    "LiteralNode",
    "BlankNode",
    "RDFNode",
    "vocab",
    "parse_rdf_rule_set",
    "parse_rdf_file",
    "RDFSyntaxError",
    "to_rdf_graph",
    "serialize",
]
