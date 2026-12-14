# shacl-rules

[![PyPI](https://img.shields.io/pypi/v/shacl-rules.svg)](https://pypi.org/project/shacl-rules/)

Derive new RDF statements and query the resulting graph with **SPARQL 1.2 RL**. The Python package accepts RDFLib graphs and reads RDF 1.2 Turtle, including directional literals and triple terms.

This checkout targets the [11 December 2026 Editor’s Draft](https://github.com/w3c/data-shapes/tree/6c5ff04017834bc6db71dec88bdbbb02402a4e5c/sparql12-rl). The [conformance report](report.md) covers the 394 official cases at that revision. Open [report.html](report.html) locally for expandable inputs, inferred graphs and an offline playground.

## Try it

Use Python 3.13 or newer. Install this checkout with `pip install .` or run the development environment with [uv](https://docs.astral.sh/uv/).

```sh
uv sync --extra dev
uv run srl analyze examples/worked.srl --show-layers
uv run srl infer examples/worked.srl examples/worked.ttl
uv run srl query examples/worked.srl examples/worked.ttl --goal "{ ?n :concerns ?component }" --json
```

The [worked example](examples/worked.srl) follows §6.7 of the draft. Five rules derive 13 triples across two strata. The query returns three notifications and their affected components.

## Use the Python API

```python
from srl import RuleEngine, SRLParser, load_graph, serialize_graph

data = load_graph(data="PREFIX : <urn:shop:> :amy :price 4, 5 .")
rules = SRLParser().parse("""
    PREFIX : <urn:shop:>
    RULE :bill { ?person :total ?sum } WHERE {
        GROUP BY ?person { ?person :price ?price } [ ?sum := SUM(?price) ]
    }
""")
engine = RuleEngine(rules)
print(serialize_graph(engine.infer(data)))
row, = engine.query(data, "{ :amy :total ?cost }")
assert int(row["cost"]) == 9
```

`infer` and `query` leave the input unchanged. `evaluate(data)` updates it in place by default. To keep a separate combined graph, call `evaluate(data, inplace=False)`.

## Compatibility

The distribution is `shacl-rules`, the import package is `srl`, and rule files use `.srl` with media type `application/sparql-rl`. Strict parsing is the default. `--legacy` enables July syntax for one release cycle. `--extensions` enables SHACL shape targeting independently. Local imports are enabled by default. Use `--no-imports` for untrusted rule documents.

- [User guide](USER_GUIDE.md) covers syntax, evaluation, RDF 1.2, CLI and imports.
- [Migration guide](docs/migration.md) includes replacement rules, the RDF encoding and the pinned baseline.
- [Examples](examples/README.md) include runnable scripts and a notebook.
- [Migration status](MIGRATION_STATUS.md) records the checks completed for this revision.

## Verify the checkout

```sh
uv run pytest
uv run python tests/run_shacl_rules_tests.py -o report.ttl --include-extensions --include-legacy
uv run python scripts/check_browser.py tests/browser/srl-engine@0.2.0-rc.1.mjs
uv run python scripts/check_wheel.py
```

The report command produces EARL, Markdown and HTML from one execution. Only official entries appear in [EARL](report.ttl), which follows the format of the W3C implementation reports. See [conformance](docs/conformance.md) for the report, the release gate and the submission steps. The JavaScript comparison uses Node.js 22 and the same bundled engine as the playground. See [LICENSE](LICENSE) and the [W3C fixture metadata](tests/w3c-baseline.json).
