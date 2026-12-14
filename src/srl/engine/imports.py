"""Cycle-safe IMPORTS processing with explicit retrieval policy."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from urllib.request import urlopen

from ..ast import RuleSet
from ..parser import SRLParser


class ImportResolutionError(Exception):
    """A required rule document could not be read or parsed."""


@dataclass(frozen=True)
class ImportPolicy:
    enabled: bool = True
    allow_network: bool = False
    timeout: float = 10.0
    max_bytes: int = 4 * 1024 * 1024

    def __post_init__(self) -> None:
        if self.timeout <= 0 or self.max_bytes <= 0:
            raise ValueError("Import limits must be positive")

    def load(self, uri: str, loader: Callable[[str], str] | None) -> str:
        parsed = urlsplit(uri)
        if not self.enabled:
            raise ImportResolutionError(f"Imports disabled: {uri}")
        if loader is not None:
            return loader(uri)
        if parsed.scheme == "file" and parsed.netloc.lower() in ("", "localhost"):
            return Path.from_uri(uri).read_text(encoding="utf-8-sig")
        if parsed.scheme in ("http", "https") and self.allow_network:
            with urlopen(uri, timeout=self.timeout) as response:
                if urlsplit(response.geturl()).scheme not in ("http", "https"):
                    raise ImportResolutionError("Invalid network redirect")
                data: bytes = response.read(self.max_bytes + 1)
                if len(data) > self.max_bytes:
                    raise ImportResolutionError(f"Import exceeds {self.max_bytes} bytes")
                return data.decode("utf-8-sig")
        raise ImportResolutionError(f"Disallowed import {uri}")


def resolve_imports(
    rule_set: RuleSet,
    *,
    base_location: str | None = None,
    loader: Callable[[str], str] | None = None,
    policy: ImportPolicy | None = None,
) -> RuleSet:
    options = policy or ImportPolicy()
    root = base_location or rule_set.source
    if root and (not urlsplit(root).scheme or Path(root).is_absolute()):
        path = Path(root).resolve()
        root = path.as_uri() + ("/" if path.is_dir() else "")
    parser = SRLParser(extensions=rule_set.extensions, legacy=rule_set.legacy)
    seen = {root}
    merged = replace(
        rule_set,
        prologue=replace(rule_set.prologue, imports=[]),
        rules=[],
        targeted_rules=[],
        data_blocks=[],
        declarations=[],
        source=root,
    )

    def visit(document: RuleSet, location: str | None) -> None:
        merged.rules.extend(document.rules)
        merged.targeted_rules.extend(document.targeted_rules)
        merged.data_blocks.extend(replace(b, source=location) for b in document.data_blocks)
        merged.declarations.extend(document.declarations)
        for ref in document.imports:
            uri = urljoin(location or "", ref.value)
            if not urlsplit(uri).scheme and loader is None:
                uri = Path(uri).resolve().as_uri()
            if not options.enabled:
                raise ImportResolutionError(f"Imports disabled: {uri}")
            if uri in seen:
                continue
            seen.add(uri)
            try:
                imported = parser.parse(options.load(uri, loader), source=uri)
            except Exception as exc:
                raise ImportResolutionError(
                    f"Could not import {uri} from {location}: {exc}"
                ) from exc
            visit(imported, uri)

    visit(rule_set, root)
    return merged
