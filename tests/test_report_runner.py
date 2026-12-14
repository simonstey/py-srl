import sys
from pathlib import Path

# The runner lives in tests/ and is imported by module name.
sys.path.insert(0, str(Path(__file__).parent))
import run_shacl_rules_tests as R

SUITE = Path(__file__).parent / "shacl12-test-suite"
EXT_MANIFEST = SUITE / "tests" / "rules-extensions" / "manifest.ttl"


def test_targeting_type_exists():
    assert R.TestType.TARGETING_EVAL.value == "RulesTargetingEvalTest"


def test_manifest_parses_targeting_entries():
    tests = R.TestManifestParser(EXT_MANIFEST).parse()
    targeting = [t for t in tests if t.test_type == R.TestType.TARGETING_EVAL]
    assert len(targeting) == 3
    adult = next(t for t in targeting if t.name == "targeting-adult-01")
    assert adult.action_ruleset is not None
    assert adult.action_data is not None
    assert adult.action_shapes is not None
    assert adult.result is not None


def test_targeting_eval_tests_pass():
    runner = R.SHACLRulesTestRunner(EXT_MANIFEST.parent)
    tests = R.TestManifestParser(EXT_MANIFEST).parse()
    for t in tests:
        if t.test_type == R.TestType.TARGETING_EVAL:
            result = runner.run_test(t)
            assert result.outcome == R.TestOutcome.PASSED, f"{t.name}: {result.message}"


def test_collect_tests_includes_extensions_only_when_asked():
    suite = SUITE
    spec_only = R.collect_tests(suite, include_extensions=False)
    with_ext = R.collect_tests(suite, include_extensions=True)
    spec_names = {t.name for t in spec_only}
    ext_names = {t.name for t in with_ext}
    assert "targeting-adult-01" not in spec_names
    assert "targeting-adult-01" in ext_names
    assert len(with_ext) == len(spec_only) + 3


def test_markdown_report_contains_summary_and_categories(tmp_path):
    runner = R.SHACLRulesTestRunner(EXT_MANIFEST.parent)
    tests = R.TestManifestParser(EXT_MANIFEST).parse()
    results = [runner.run_test(t) for t in tests]
    gen = R.MarkdownReportGenerator()
    gen.add_results(results, runner=runner)
    out = tmp_path / "report.md"
    gen.serialize(out)
    text = out.read_text(encoding="utf-8")
    assert "# " in text  # has a title
    assert "Targeting extension" in text  # extension section rendered
    assert "targeting-adult-01" in text  # test name in a row
    assert "<details>" in text  # collapsible source
    assert "✅" in text or "❌" in text  # outcome badge


def test_html_report_is_self_contained(tmp_path):
    runner = R.SHACLRulesTestRunner(EXT_MANIFEST.parent)
    tests = R.TestManifestParser(EXT_MANIFEST).parse()
    results = [runner.run_test(t) for t in tests]
    gen = R.HtmlReportGenerator()
    gen.add_results(results, runner=runner)
    out = tmp_path / "report.html"
    gen.serialize(out)
    html = out.read_text(encoding="utf-8")
    assert html.lstrip().lower().startswith("<!doctype html>")
    assert "<style>" in html  # inline CSS, self-contained
    assert "targeting-adult-01" in html
    assert '<details class="row"' in html  # rows expand in place to reveal source
    assert "http" not in html.split("<style>")[1].split("</style>")[0]  # no external CSS URL


def test_html_report_shows_inferred_triples(tmp_path):
    """Eval/targeting rows surface the triples the engine actually inferred."""
    runner = R.SHACLRulesTestRunner(EXT_MANIFEST.parent)
    tests = R.TestManifestParser(EXT_MANIFEST).parse()
    results = [runner.run_test(t) for t in tests]
    # The engine records inferred Turtle on every eval/targeting result.
    assert any(r.inferred and "ex:adult" in r.inferred for r in results)
    gen = R.HtmlReportGenerator()
    gen.add_results(results, runner=runner)
    out = tmp_path / "report.html"
    gen.serialize(out)
    html = out.read_text(encoding="utf-8")
    assert "inferred (actual)" in html  # labelled distinctly from the input files
    assert "snip-inferred" in html


def test_html_report_embeds_playground(tmp_path):
    """The report ships the interactive SRL playground and all its presets."""
    gen = R.HtmlReportGenerator()
    gen.add_results([])
    out = tmp_path / "report.html"
    gen.serialize(out)
    html = out.read_text(encoding="utf-8")
    # The playground section, its embedded engine, and the client module.
    assert 'id="playground"' in html
    assert R.HtmlReportGenerator._ENGINE_PKG in html
    assert "data:text/javascript;base64," in html
    assert R.REVISION in html
    assert 'id="pg-goal"' in html and 'id="pg-legacy"' in html
    assert 'id="pg-bindings"' in html
    assert '<script type="module">' in html
    # Every preset scenario is seeded into the page.
    for preset in R.PLAYGROUND_PRESETS:
        assert f'data-preset="{preset["id"]}"' in html
    # The opt-in extension is fenced as non-spec, and the shapes editor exists.
    assert "not part of the W3C SPARQL 1.2 RL specification" in html
    assert 'id="pg-shapes"' in html
    # The client-side engine is credited with a link to its npm package.
    pkg_name = R.HtmlReportGenerator._ENGINE_PKG.split("@")[0]
    assert f"https://www.npmjs.com/package/{pkg_name}" in html
    assert "powered by" in html


def test_playground_presets_are_well_formed():
    """Non-extension presets must parse and validate against the reference impl."""
    from srl import SRLParser, validate_rule_well_formedness

    for preset in R.PLAYGROUND_PRESETS:
        parser = SRLParser(extensions=bool(preset.get("extension")))
        rule_set = parser.parse(preset["rules"])
        for rule in rule_set.rules:
            validate_rule_well_formedness(rule)
