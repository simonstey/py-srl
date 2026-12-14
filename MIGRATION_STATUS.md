# SPARQL 1.2 RL migration

The implementation targets the [11 December 2026 Editor’s Draft](https://github.com/w3c/data-shapes/tree/6c5ff04017834bc6db71dec88bdbbb02402a4e5c/sparql12-rl). The W3C checkout is pinned to `6c5ff04017834bc6db71dec88bdbbb02402a4e5c`. The pre-migration Python implementation and its previous mirror are reproducible at `6029694`.

| Phase | State | Verification evidence |
|---|---|---|
| 0 · Conformance baseline | Verified | 538 upstream files, 394 official entries. Reproduced 245 passes and 149 failures before engine changes. |
| 1 · Grammar and parser | Verified | 212/212. All four combinations of legacy and targeting modes build. |
| 2 · AST and validation | Verified | 86/86. The engine validates resolved documents and targeted rules. |
| 3 · RDF 1.2 | Verified | 4/4 illustrative uses, structural RDF 1.2 round trips and exact link-2 regression pass. The unreferenced upstream expected graph adds two links to :x5, absent from its input. |
| 4 · Dependencies | Verified | 21/21. Predicate index comparison and the worked example pass. |
| 5 · Evaluation | Verified | All 75 evaluation and example cases pass. Section 6.7 produces six edges, two strata and 13 inferred triples. |
| 6 · Expressions | Verified | All 53 built-ins exercised. Additional error, arithmetic, clock and lazy evaluation regressions pass. |
| 7 · Imports | Verified | Local diamond with a root cycle, custom resolver, size limits and blocked imports tested offline. |
| 8 · API and CLI | Verified | Inference, eval --results-only, JSON queries, provenance and CLI error regressions pass. |
| 9 · Extensions | Verified | 3/3 extension tests. Imported shape gate, extended RDF codec, grounding and provenance pass. |
| 10 · Release preparation | Verified | Documentation, examples, notebook, CI configuration, canonical reports, archive checks and isolated wheel installations on Windows and Linux passed local checks. |
| 11 · TypeScript and browser | Verified | 463/463 package tests, type check, lint and build pass. Both builds pass 394/394 and 17 query comparisons. Chromium also passed 394/394 and exercised all eight presets, legacy mode and import denial. |

## Verification log

Verified on 14 December 2026. All 12 implementation phases are complete. The [HTML report](report.html), [Markdown report](report.md) and [EARL assertions](report.ttl) come from the same run.

| Check | Result |
|---|---|
| Windows, Python 3.13.15 | 709 passed, 85% coverage |
| Ubuntu under WSL, Python 3.13.18 | 709 passed |
| Distribution | Built the source archive and wheel, checked the archive for local state, installed into isolated Windows and Linux environments and ran the API and CLI |
| Static checks | Black and isort passed, mypy passed 29 modules |
| Evaluation paths | All 75 official graphs match across inference, combined graph, in-place execution and provenance |
| Browser | Embedded srl-engine 0.2.0-rc.1 passed all 394 cases in Chromium. The module and package builds each passed 17 shared query comparisons |
| Report integrity | 394 unique official EARL assertions, 398 expandable HTML rows and 78 expected/actual graph pairs with targeting included |

The browser bundle SHA-256 is `8d27bbb1987b9c8393389408ecd787ea948536214b4df8eff97a089c6a1f3923`. The companion source changes are in the sibling `shacl-rules/packages/srl-engine` checkout. See [the migration guide](docs/migration.md) for rebuild and upstream comparison commands.


* The pinned Python runner returned 394 official passes, 3 separate targeting passes, 1 legacy pass, 0 failures and 0 untested cases.
* The starting static checks reported 260 mypy errors and 24 files requiring Black. The Python 3.13 work already in the workspace was retained.

## Release status

The Python build and JavaScript prerelease are local. The GitHub Actions jobs have been configured and their checks exercised locally. Hosted workflow execution, registry publication, Pages deployment and W3C submission remain release actions.
