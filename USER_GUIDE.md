# SPARQL 1.2 RL user guide

This guide covers the [11 December 2026 draft](https://github.com/w3c/data-shapes/tree/f8f2489a46b16bb4ea799b40c4c9b09acbdfff60/sparql12-rl). Install the checkout with `uv sync --extra dev`. Run the examples below from the repository root.

## Write a rule document

```sparql
PREFIX : <http://example/>
DATA { :eve :parent :dan }
RULE :direct { ?child :ancestor ?parent } WHERE {
    ?child :parent ?parent
}
RULE { ?child :ancestor ?ancestor } WHERE {
    ?child :parent/:ancestor ?ancestor
}
```

A rule has an optional name, a head template and a body. `DATA` contributes ground facts. A body matches its patterns from left to right. The example repeatedly derives ancestors until no new triples appear.

- Use `PREFIX` to define names and `BASE` to resolve relative IRIs. Directives apply from their position in the document. `parse_file` uses the document URI as its initial base. `parse(text, source=uri)` sets the same context for a string.
- Rule bodies allow sequence and inverse paths, such as `:parent/^:parent`. Use recursive rules for closure. Paths in head templates and DATA are invalid.
- `SET(?total := ?price * ?quantity)` introduces a fresh variable. `FILTER(?total > 10)` keeps solutions whose expression evaluates to true. Bind inputs before using them. A failed expression removes that solution. `NOW()` is stable for one evaluation.
- `NOT { ?x :blocked true }` rejects an outer solution if the inner pattern matches. Local bindings stay inside the negation. A name introduced there remains reserved when the pattern ends.
- Head variables must be in scope. A blank node in a pattern is a hidden variable local to a contiguous block. Reusing a blank-node label across separate blocks is invalid. In a head, a blank node is fresh for each solution and shared across that solution’s templates.

## Distinguish input from derived facts

The base graph G0 is the original input. GE combines the input, imported and local DATA facts, and rule conclusions. GI contains the triples added to G0. In-place evaluation preserves a snapshot of G0 for grounded matching.

```sparql
PREFIX : <urn:shop:>
DATA { :bob :price 7 }
RULE { ?who :original true } WHERE GROUND { ?who :price ?p }
RULE { ?who :added true } WHERE {
    ?who :price ?p
    NOT GROUND { ?who :price ?p }
}
```

If the input contains only Amy’s price, the first rule marks Amy. The second marks Bob. `WHERE GROUND` selects G0 for the body, and `NOT GROUND` checks absence in G0 even when the surrounding body uses GE.

## Group solutions

```sparql
PREFIX : <urn:shop:>
RULE { ?who :total ?sum . ?who :items ?count } WHERE {
    GROUP BY ?who { ?who :price ?price }
    [ ?sum := SUM(?price), ?count := COUNT(DISTINCT ?price) ]
}
```

The group sees outer bindings for shared keys. Only keys and aggregation targets become visible outside it. The inner pattern can use triple patterns, filters and assignments. Groups can follow each other. A group without `BY` aggregates all matches, including the empty multiset. On empty input `COUNT` and `SUM` return zero. An empty `MIN` or `MAX`, or a nonnumeric sum, drops the affected group. `COUNT(*)` counts mappings. `COUNT(DISTINCT *)` deduplicates complete mappings.

## Prepare and evaluate

```python
from srl import RuleEngine, SRLParser, load_graph

document = SRLParser().parse_file("examples/worked.srl")
engine = RuleEngine(document, max_iterations=1000)
data = load_graph("examples/worked.ttl")
assert len(engine.get_layers()) == 2
inferred = engine.infer(data)
combined, origins = engine.evaluate_with_provenance(data, inplace=False)
assert len(inferred) == len(origins) == 13
rows = engine.query(data, "{ ?notification :concerns ?component }")
assert len(rows) == 3
```

Parsing constructs the AST. The engine resolves imports and checks variable scope. `stratify()` checks dependencies before execution. Dependencies through negation, groups and run-once rules can require a strictly higher stratum. A recursive cycle with a closed dependency raises `StratificationError`. Assignments, head blank nodes and variable-containing head triple terms require special treatment to prevent unsafe recursion. Within each stratum, run-once rules precede the general fixed point. Exceeding the iteration cap raises `EvaluationError`.

| Operation | Result |
|---|---|
| `engine.infer(data)` | GI, input unchanged |
| `engine.evaluate(data, inplace=False)` | Separate GE |
| `engine.evaluate(data)` | GE in the supplied graph |
| `engine.evaluate(data, inplace=False, results_only=True)` | GI |
| `engine.evaluate_with_provenance(data, inplace=False)` | GE and first derivations as `(triple, rule_index, stratum)` with zero-based indices and `-1, -1` for DATA |
| `engine.query(data, goal)` | List of solution mappings over GE |

Each call evaluates independently, so generated blank-node identifiers may differ. Use `graphs_isomorphic` to compare graphs. The query API accepts a `RuleBody` or a braced body string. The latter is a project convention for the draft’s goal operation. Goals inherit the final base and prefixes. They keep duplicate visible solutions and omit generated variables. A successful empty goal produces one empty mapping. Read a term with `row["component"]` or inspect `row.bindings`.

## Read and write RDF 1.2

```python
from srl import load_graph, serialize_graph, graphs_isomorphic

graph = load_graph(data='PREFIX : <urn:x:> :a :fact <<( :s :p "hello"@en--ltr )>> .')
text = serialize_graph(graph)
assert graphs_isomorphic(graph, load_graph(data=text))
```

RDFLib graphs carry ordinary RDF terms plus `RDFTripleTerm` and `DirectionalLiteral`. Use the package I/O helpers for triple terms and base direction. Turtle and N-Triples use the bundled PyOxigraph dependency for RDF 1.2 input. The API accepts a single graph. Unsupported output formats raise an error if writing them would lose RDF 1.2 information.

## Control imports

`IMPORTS <common.srl>` resolves relative to its declaring document. The loader follows cycles and diamonds once per resolved URI. Missing, malformed or prohibited documents fail preparation. Local paths and local file URIs are allowed by default. Set `ImportPolicy(enabled=False)` to deny all imports.

```python
from srl import ImportPolicy, RuleEngine, SRLParser

document = SRLParser().parse("IMPORTS <memory:library>")
library = {"memory:library": "DATA { <urn:a> <urn:p> 1 }"}
engine = RuleEngine(document, import_loader=library.__getitem__)
network = ImportPolicy(allow_network=True, timeout=5, max_bytes=524288)
```

Pass `import_policy=network` to permit HTTP and HTTPS with the indicated limits. The built-in network defaults are ten seconds and four MiB per response. A supplied loader is responsible for its own retrieval restrictions and returns rule text. The offline playground displays an error on imports. JavaScript embedders can provide a resolver to `buildAST`.

## Command line

Global switches appear before the command.

```sh
uv run srl parse examples/worked.srl
uv run srl analyze examples/worked.srl --show-layers
uv run srl -v eval examples/worked.srl examples/worked.ttl -o combined.ttl
uv run srl infer examples/worked.srl examples/worked.ttl -o inferred.ttl
uv run srl query examples/worked.srl examples/worked.ttl --goal "{ ?n :concerns ?x }" --json
uv run srl --no-imports parse examples/worked.srl
uv run srl --legacy parse examples/legacy/previous.srl
uv run srl shacl examples/shape_targeting.srl examples/shape_targeting_data.ttl --shapes examples/shape_targeting_shapes.ttl
```

`eval --results-only` returns the inference graph. Choose `--output-format nt` for N-Triples or `--output-format json` for query results. Use `-o` with `query` to write JSON. `--allow-network-imports`, `--import-timeout` and `--import-max-bytes` configure retrieval. See the [migration guide](docs/migration.md) for legacy syntax, targeting, and RDF-encoded rules.
