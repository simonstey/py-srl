# Conformance and the W3C implementation report

`shacl-rules` is tested against the official SPARQL 1.2 RL test suite of the W3C Data Shapes
Working Group. The results are kept as an EARL implementation report in the format the working
group collects. This page describes what is tested, how the report is produced and checked, how a
release is gated on it, and how to submit it.

## What is tested

The suite is mirrored byte for byte under `tests/shacl12-test-suite/tests/sparql-rl/`. The
[baseline](../tests/w3c-baseline.json) records the upstream commit, the number of files and entries,
and a SHA-256 checksum for every file.

| Folder | Entries | Kind |
|---|---|---|
| `syntax` | 212 | 146 positive, 66 negative |
| `wellformed` | 86 | 40 positive, 46 negative |
| `stratification` | 21 | 11 positive, 10 negative |
| `eval` | 66 | evaluation |
| `eval2` | 4 | evaluation |
| `examples` | 5 | evaluation |

A negative test passes only when the rule set is rejected at the stage the test names. An evaluation
test passes when the inference graph is isomorphic to the expected graph. The three shape targeting
tests and the legacy syntax check run in the same pass, and never appear in the EARL report.

## Running the tests

```sh
uv run pytest -m w3c
uv run python tests/run_shacl_rules_tests.py --check report.ttl
uv run python tests/run_shacl_rules_tests.py -o report.ttl --include-extensions --include-legacy
uv run python scripts/check_wheel.py --conformance wheel-report
```

- `pytest -m w3c` runs the 394 official entries as individual tests. Their ids are the keys the W3C
  page uses, such as `syntax/test_1`.
- `--check` runs the suite and compares the outcomes and the pinned revision with a committed
  report. It writes nothing.
- `-o` writes the EARL, Markdown and HTML reports. Use it to regenerate the root reports when an
  outcome or the pin changes, and commit the three files together.
- `check_wheel.py --conformance` builds the wheel, installs it into an empty environment and runs
  the suite against that install, not against the source tree.

## The report

The working group collects one EARL file in Turtle per implementation, in
`shacl12-test-suite/reports/sparql-rl/` of [w3c/data-shapes](https://github.com/w3c/data-shapes).
Its report page reads, for each assertion, the test IRI, the outcome and the date of the result, and
for the implementation its name, homepage and description. A result for a test that is not in the
suite is shown as an unknown test.

The report written by `tests/run_shacl_rules_tests.py` follows that shape:

- one `earl:Assertion` per official entry, in manifest order, and nothing else;
- one UTC timestamp per run, used for `dct:issued` and every `dct:date`;
- the implementation as `doap:Project`, named `shacl-rules (py-srl)`, with its version and the
  pinned upstream commit in the description and a `doap:release`;
- the developer as `earl:Assertor`.

Two runs with the same results differ only in the timestamp and the version. Set
`SOURCE_DATE_EPOCH` to fix the timestamp. `tests/test_earl_contract.py` applies the reading rules
of the W3C page to a generated report and to the committed `report.ttl`.

To see the report exactly as the working group will, serve their page locally. With a checkout of
`w3c/data-shapes` next to this repository:

```sh
git -C ../data-shapes fetch origin gh-pages
uv run python scripts/preview_w3c_page.py ../data-shapes --others
```

Open the printed address. `--others` adds the reports that other implementations have filed.

## Known failures

`tests/w3c-expected-failures.json` lists official tests that are known to fail, keyed like the W3C
page, each with a reason and, ideally, an issue link:

```json
{
  "syntax/test_17": {
    "reason": "Nested annotation blocks are not parsed yet",
    "issue": "https://github.com/simonstey/py-srl/issues/123"
  }
}
```

A run passes only when the failing official tests are exactly the listed ones. A failure that is not
listed is a regression. A listed test that passes fails the run until the entry is removed, and so
does an entry for a test that no longer exists. The EARL report always states the real outcome, so a
listed test is reported as `earl:failed`. The file is empty today: all 394 entries pass.

## Moving the pin

```sh
git -C ../data-shapes fetch origin gh-pages
uv run python scripts/sync_w3c.py ../data-shapes --compare origin/gh-pages
uv run python scripts/sync_w3c.py ../data-shapes --write --revision <commit>
uv run pytest
uv run python scripts/check_browser.py tests/browser/srl-engine@0.2.0-rc.1.mjs
uv run python tests/run_shacl_rules_tests.py -o report.ttl --include-extensions --include-legacy
```

1. `--compare` lists every changed, added or removed file and exits nonzero when there is one. It
   reads git objects, so the other checkout's working tree is left alone.
2. Review the changes, then pin a full commit with `--write --revision`. This rewrites the mirror and
   the baseline, including the entry counts.
3. Fix what now fails, or record it in the ledger with a reason.
4. Update the links to the pinned draft in the documentation, and regenerate the root reports.

`compare-upstream.yml` does the first step every week and also runs the current upstream suite
against this implementation. When something differs or fails, it opens or comments on one tracking
issue.

## Releasing

A release is built and tested by CI. Uploading to PyPI is done by hand.

```sh
git tag v0.2.0
git push origin v0.2.0
```

`release.yml` then:

1. builds the wheel and the source archive;
2. on Ubuntu and Windows, installs that wheel into an empty environment, checks that its version
   equals the tag and runs the official suite against it;
3. only if both pass, creates a **draft** GitHub release with the wheel, the source archive,
   `SHA256SUMS`, `shacl-rules-sparql-rl-earl.ttl`, `report.md` and `report.html`.

A failing official test leaves no draft and no artifacts. To finish the release, download the wheel
and the source archive from the draft, compare them with `SHA256SUMS`, upload exactly those files
and publish the draft:

```sh
uv publish shacl_rules-0.2.0-py3-none-any.whl shacl_rules-0.2.0.tar.gz
gh release edit v0.2.0 --draft=false
```

Running the workflow by hand from the Actions tab is a dry run: it builds and tests, and creates no
release.

## Submitting the report to W3C

1. Take `shacl-rules-sparql-rl-earl.ttl` from the release.
2. In a fork of `w3c/data-shapes`, on a branch from `gh-pages`, put it in
   `shacl12-test-suite/reports/sparql-rl/`, replacing the previous version.
3. Open a pull request against `gh-pages`.

The working group also accepts the file by email to `public-shacl@w3.org`.

## What CI runs

| Workflow | When | What |
|---|---|---|
| `conformance-report.yml` | pull requests, pushes to `main` | Committed report is current, full suite, browser parity, pytest, formatting, typing, build, suite against the isolated wheel. Ubuntu and Windows. |
| `release.yml` | tags `v*` | Build, suite against the built wheel, draft release with the report. |
| `compare-upstream.yml` | weekly | Pin against upstream, upstream suite against this code, tracking issue. |
| `pages.yml` | pushes to `main` | Publishes `report.html`, `report.md` and `report.ttl`. |
