"""SPARQL 1.2 RL syntax parsing. Validation is a separate operation."""

import warnings
from functools import lru_cache
from pathlib import Path
from typing import cast

from lark import Lark, UnexpectedInput
from lark.exceptions import VisitError

from ..ast import Prologue, RuleBody, RuleSet, WellFormednessError
from .transformer import SRLTransformer


class ParseError(Exception):
    """Raised when parsing fails."""


class ExtensionError(Exception):
    """Raised when an opt-in extension feature is used without enabling it."""


@lru_cache(maxsize=4)
def _grammar(extensions: bool, legacy: bool) -> Lark:
    resources = ["grammar.lark"]
    if legacy:
        resources.append("grammar-legacy.lark")
    if extensions:
        resources.append("grammar-ext.lark")
    grammar = "\n".join(
        Path(__file__).with_name(name).read_text(encoding="utf-8") for name in resources
    )
    if legacy and extensions:
        grammar += '\n%override rule2: "IF"i body_pattern "THEN"i iri? for_clause? head_template'
    return Lark(
        grammar, start=["rule_set", "body_pattern"], parser="lalr", propagate_positions=True
    )


class SRLParser:
    """Parse SPARQL-RL, with independent opt-ins for targeting and legacy syntax."""

    def __init__(self, extensions: bool = False, legacy: bool = False) -> None:
        self.extensions = extensions
        self.legacy = legacy
        if legacy:
            warnings.warn(
                "Legacy syntax will be removed after this compatibility cycle",
                DeprecationWarning,
                stacklevel=2,
            )
        self.parser = _grammar(extensions, legacy)

    def _parse(
        self, text: str, start: str, source: str | None, context: Prologue | None = None
    ) -> object:
        try:
            text.encode("utf-8")
            tree = self.parser.parse(text, start=start)
            transformer = SRLTransformer(self.extensions, source, context)
            return transformer.transform(tree)
        except UnexpectedInput as exc:
            raise ParseError(
                f"{source or '<input>'}:{exc.line}:{exc.column}: {exc.get_context(text)}"
            ) from exc
        except VisitError as exc:
            # A transformer bug must not count as a successful negative syntax case.
            if not isinstance(exc.orig_exc, (ValueError, WellFormednessError)):
                raise
            raise ParseError(f"{source or '<input>'}: {exc}") from exc
        except ValueError as exc:
            raise ParseError(f"{source or '<input>'}: {exc}") from exc

    def parse(self, text: str, *, source: str | None = None) -> RuleSet:
        rules = cast(RuleSet, self._parse(text, "rule_set", source))
        rules.source = source
        rules.extensions = self.extensions
        rules.legacy = self.legacy
        return rules

    def parse_goal(self, text: str, context: Prologue) -> RuleBody:
        return cast(RuleBody, self._parse(text, "body_pattern", None, context))

    def parse_file(self, filepath: str | Path) -> RuleSet:
        path = Path(filepath).resolve()
        return self.parse(path.read_text(encoding="utf-8-sig"), source=path.as_uri())
