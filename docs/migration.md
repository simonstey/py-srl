# Migrating July 2026 rule documents

The [11 December 2026 SPARQL 1.2 RL draft](https://github.com/w3c/data-shapes/tree/6c5ff04017834bc6db71dec88bdbbb02402a4e5c/sparql12-rl) uses `application/sparql-rl`. The distribution, Python import, CLI and file suffix remain `shacl-rules`, `srl`, `srl` and `.srl`. Python 3.13 is the minimum version. PyOxigraph installs with the package.

## Compatibility window

Strict parsing is the default. For one release cycle use `SRLParser(legacy=True)` or `srl --legacy` for [previous syntax](../examples/legacy/previous.srl). The Python API issues a `DeprecationWarning`. The CLI writes a warning to stderr. The engine never rewrites source documents. Migrate the root document and each imported file together.

Replace `IF { body } THEN { head }` with `RULE { head } WHERE { body }`. The expression function `IF(test, yes, no)` stays available. Replace the three historical declarations with explicit rules.

```sparql
PREFIX : <http://example/>

# TRANSITIVE(:ancestor)
RULE { ?x :ancestor ?z } WHERE { ?x :ancestor/:ancestor ?z }

# (:friend) SYMMETRIC
RULE { ?y :friend ?x } WHERE { ?x :friend ?y }

# INVERSE(:parent, :child)
RULE { ?y :child ?x } WHERE { ?x :parent ?y }
RULE { ?y :parent ?x } WHERE { ?x :child ?y }
```

Use `WHERE GROUND` and `NOT GROUND` for reads of the original input. Use `DATA` for ground facts added during evaluation. Check documents with `srl parse` and `srl analyze --show-layers`. Move any blank-node labels reused across pattern blocks to explicit variables. Avoid reusing a variable introduced only within a group or negation. See the [user guide](../USER_GUIDE.md) for aggregation and query semantics.

## Extensions

Use `SRLParser(extensions=True)` with `RuleEngine(document, extensions=True, shapes_graph=shapes)` for `FOR ?focus IN :Shape`. On the CLI use `--extensions` and `--shapes` or the `shacl` command. Focus nodes must conform to the specified shape. The [SHACL support matrix](shacl-core-support-matrix.md) records supported constraints. This switch is independent of legacy syntax.

The project retains the historical RDF rule vocabulary `http://www.w3.org/ns/shacl-rules#`. The [extension vocabulary](extensions.ttl) at `https://simonstey.github.io/py-srl/ns/extensions#` encodes grounding, groups, aggregate assignments and imports. This document format and shape targeting are project extensions. They are excluded from W3C totals.

```python
from srl import SRLParser
from srl.rdf import parse_rdf_rule_set, to_rdf_graph

source = """PREFIX : <urn:shop:>
RULE { :summary :count ?n } WHERE GROUND {
  GROUP { ?s :price ?p } [ ?n := COUNT(DISTINCT ?s) ]
}"""
document = SRLParser().parse(source)
encoded = to_rdf_graph(document)
restored = parse_rdf_rule_set(encoded)
assert restored.rules[0].evalground
```

Use `srl eval rules.ttl data.ttl --format rdf` for encoded rules. Imported rule documents inherit the parser modes. Network retrieval requires explicit opt-in. Applications processing untrusted inputs can disable all imports.

## Reproduce and update the baseline

The previous grammar, W3C tests and reports are preserved at `6029694`. Use a separate checkout of that revision for comparison. The [current mirror metadata](../tests/w3c-baseline.json) records the upstream source, license, date and SHA-256 checksums. Two official illustrative-use entries select the same link-1 files. The separate link-2 regression records the two additional links to a missing `:x5` in its unreferenced expected graph. The upstream files stay byte-for-byte intact.

With sibling checkouts of `w3c/data-shapes` and `shacl-rules`, run the following from py-srl.

```sh
uv run python scripts/sync_w3c.py ../data-shapes --compare origin/gh-pages
uv run python scripts/check_browser.py --export
uv run python scripts/build_playground.py
uv run python scripts/check_browser.py tests/browser/srl-engine@0.2.0-rc.1.mjs
uv run python tests/run_shacl_rules_tests.py -o report.ttl --include-extensions --include-legacy
```

The comparison reads git objects and exits nonzero on differences. Review the changed files before pinning a commit with `--write --revision <commit>`, which also records the entry counts. Review parser references separately. See [conformance](conformance.md) for the whole procedure, the known-failure ledger and the release steps. The export refreshes the companion Vitest vectors. Install the companion workspace dependencies with `npm ci` in that checkout before rebuilding the browser bundle. The embedded prerelease uses local sources and includes third-party notices. Publishing it is a separate release action.
