# AGENTS.md

This file provides guidance to Codex (claude.ai/code) when working with code in this repository.

## What this is

`shacl-rules` implements the [11 December 2026 SPARQL 1.2 RL Editor’s Draft](https://github.com/w3c/data-shapes/tree/6c5ff04017834bc6db71dec88bdbbb02402a4e5c/sparql12-rl). Keep the Python package `srl`, CLI `srl`, distribution `shacl-rules` and `.srl` files. Use imports from `srl`.

## Language and compatibility

- Strict documents use `RULE iri? { head } WHERE GROUND? { body }`. `IF { body } THEN { head }` and historical declarations require `legacy=True` for one compatibility cycle. The IF expression remains valid. Targeting via `FOR ?v IN :Shape` requires `extensions=True` independently.
- Assign fresh variables with `SET(?v := expr)`. The supported built-ins are production [126]. Keep BIND, EXISTS, BOUND, RAND, COALESCE and hash functions out of the grammar. Only sequence and inverse paths are supported, in bodies only.
- `GROUP BY ?key { ... } [ ?n := COUNT(*) ]` exposes keys and aggregation targets. COUNT supports DISTINCT and star. MIN, MAX and SUM take a variable. Check both in-scope and in-use variables. Local variables in NOT and GROUP stay reserved. A pattern blank node is local to a single triple block.
- `WHERE GROUND` and `NOT GROUND` match the original input, excluding DATA and rule conclusions. Network imports require opt-in. Imported documents inherit parser modes.

## Commands

Use uv and Python 3.13 or later.

```sh
uv sync --extra dev
uv run pytest
uv run pytest --cov=srl --cov-report=term-missing
uv run black --check src tests
uv run isort --check-only src tests
uv run mypy src
uv build
uv run python scripts/check_wheel.py --conformance wheel-report
uv run pytest -m w3c
uv run python tests/run_shacl_rules_tests.py --check report.ttl
uv run python tests/run_shacl_rules_tests.py -o report.ttl --include-extensions --include-legacy
uv run python scripts/preview_w3c_page.py ../data-shapes --others
uv run python scripts/check_browser.py tests/browser/srl-engine@0.2.0-rc.1.mjs
uv run srl parse examples/worked.srl
uv run srl analyze examples/worked.srl --show-layers
uv run srl -v eval examples/worked.srl examples/worked.ttl -o result.ttl
uv run srl infer examples/worked.srl examples/worked.ttl
uv run srl query examples/worked.srl examples/worked.ttl --goal "{ ?n :concerns ?component }" --json
```

Keep all 394 W3C entries at their intended validation stages. The root reports are canonical. See [the migration guide](docs/migration.md) for compatibility modes and the browser build, and [conformance](docs/conformance.md) for the W3C report format, the pin update, the release gate and the W3C submission.

- The full pytest suite takes about 25 s. Run it whole.
- The conformance runner with `-o` rewrites the tracked `report.ttl`, `report.md` and `report.html`. Run it only to regenerate them, and commit all three together. `--check report.ttl` verifies the committed report and writes nothing.
- `report.ttl` must keep the shape the W3C report page reads. `tests/test_earl_contract.py` guards it. Official results only, manifest order, one timestamp per run.
- A failing official test goes into `tests/w3c-expected-failures.json` with a reason, or gets fixed. The gate fails on an unlisted failure and on a listed test that passes.
- Read counts and the pinned revision from `tests/w3c-baseline.json` (`runner.BASELINE`). Never hard-code them.
- Releases: push a `v*` tag. `release.yml` runs the suite against the built wheel and prepares a draft release. PyPI upload and the W3C pull request are manual.
- Report versions come from hatch-vcs: a dev string off a tag, a clean one on a `v*` tag. `--project-version` overrides it.
- Sibling `../data-shapes`: `git fetch origin gh-pages` only. The scripts read git objects (`origin/gh-pages`), so never move its working tree.
- After a pin move, `git grep <old short hash>` must be empty outside `report.*` and the fixtures. Six documents and the `grammar.lark` header cite the pinned commit.
- CI runs Black and isort on `src tests` only. Format `scripts/` yourself.
- rdflib normalizes `xsd:dateTime` lexicals when read back (`Z` becomes `+00:00`). Assert lexical forms on the Turtle text.
- Workflows: validate YAML with `uv run --no-project --with pyyaml python`. `workflow_dispatch` only works once the file is on `main`.
- `scripts/check_browser.py` needs Node on PATH. `scripts/build_playground.py` needs a sibling `../shacl-rules` checkout. `scripts/sync_w3c.py` needs a `w3c/data-shapes` checkout.
- `conformance-report.yml` runs these checks on every pull request, on Ubuntu and Windows.

## Architecture

- `src/srl/parser` contains the Lark LALR grammar and transformer. Reference the pinned BNF for grammar changes. Package all three grammars and test all four mode combinations. Each parse starts with fresh document context.
- `src/srl/ast/nodes.py` contains syntax nodes and variable validation. `Rule.is_run_once()` covers SET, grouping, blank-node heads and variable-containing triple terms. Keep value objects immutable.
- `src/srl/engine/stratification.py` builds open and closed dependencies. Closed edges require strictly later strata. Grounded reads add no dependencies. Reject recursive closed edges.
- `engine.py` shares import processing, validation and evaluation across inference, query, provenance and evaluation. Run-once rules precede each stratum’s fixed point. Respect the iteration bound. `evaluate` mutates its input by default. `infer` and `query` preserve it.
- `rules.py` evaluates bodies in order using `solutions.py`, `expressions.py` and `aggregation.py`. Preserve mapping multiplicity and fresh blank nodes per solution.
- `src/srl/rdf/adapter.py` bridges RDFLib and PyOxigraph. The RDF rule reader and writer are a project extension. Keep the historical namespace and add project terms under `srlx`.
- `src/srl/cli` contains rich-click commands, JSON query results and diagnostic formatting.

## Tracked and pinned files

- `CLAUDE.md` is gitignored. `AGENTS.md` is its tracked twin. Mirror every edit.
- `tests/shacl12-test-suite/tests/sparql-rl/**` is byte-exact (`-text`) and SHA-256 pinned in `tests/w3c-baseline.json`. Never edit or re-save those files. Refresh with `scripts/sync_w3c.py --write --revision <commit>`.
- `tests/browser/*.mjs` is a generated bundle, also `-text`. Rebuild it with `scripts/build_playground.py`, never by hand.
- Git tracks only allowlisted files under `docs/`. A new doc needs an entry in `.gitignore` and in the sdist `include` list in `pyproject.toml`.

## Conventions

- **Conventional commits** always (`feat:`, `fix:`, `docs:`, `test:`, ...).
- Regenerated `report.*` files go in their own `chore(report):` commit.
- Strict typing: annotate everything; `Any` only for dynamically-typed expression-evaluation results.
- Debug parse issues with `scripts/debug_parser.py` (Lark tree) and `scripts/debug_transform.py` (AST); or `srl -v parse` for AST detail.
