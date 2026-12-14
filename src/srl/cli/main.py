"""Command line interface to the SPARQL 1.2 RL engine."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import rich_click as click
from rdflib import BNode, Literal, URIRef
from rdflib.term import Node
from rich.table import Table
from rich.text import Text

from .. import (
    DirectionalLiteral,
    ImportPolicy,
    ImportResolutionError,
    ParseError,
    RDFTripleTerm,
    RuleEngine,
    SRLParser,
    StratificationError,
    WellFormednessError,
    load_graph,
    serialize_graph,
)
from ..engine.stratification import _build_combined_edges
from ..rdf import RDFSyntaxError, parse_rdf_file
from .formatting import (
    console,
    display_evaluation_results,
    display_focus_nodes,
    display_rule_set_summary,
    display_strata,
)

FORMAT_MAP = {
    ".ttl": "turtle",
    ".turtle": "turtle",
    ".rdf": "xml",
    ".xml": "xml",
    ".nt": "nt",
    ".ntriples": "nt",
    ".n3": "n3",
    ".jsonld": "json-ld",
    ".json": "json-ld",
    ".trig": "trig",
    ".nq": "nquads",
}


def detect_format(filepath: str) -> str:
    """Detect RDF format from file extension."""
    ext = Path(filepath).suffix.lower()
    return FORMAT_MAP.get(ext, "turtle")


@contextmanager
def _diagnostics() -> Iterator[None]:
    try:
        yield
    except (
        ParseError,
        RDFSyntaxError,
        WellFormednessError,
        ImportResolutionError,
        StratificationError,
    ) as exc:
        stage = {
            ParseError: "Syntax",
            RDFSyntaxError: "RDF syntax",
            WellFormednessError: "Well-formedness",
            ImportResolutionError: "Import",
            StratificationError: "Stratification",
        }[type(exc)]
        raise click.ClickException(f"{stage} error: {exc}") from exc
    except Exception as exc:
        raise click.ClickException(f"Evaluation error: {exc}") from exc


@click.group()
@click.option("-v", "--verbose", is_flag=True, help="Show rule details and provenance.")
@click.option(
    "--legacy", is_flag=True, help="Enable deprecated IF/THEN and declarations for one release."
)
@click.option("-x", "--extensions", is_flag=True, help="Enable FOR targeting.")
@click.option("--allow-network-imports", is_flag=True, help="Allow HTTP and HTTPS imports.")
@click.option("--no-imports", is_flag=True, help="Fail on any IMPORTS directive.")
@click.option("--import-timeout", type=click.FloatRange(min=0, min_open=True), default=10.0)
@click.option("--import-max-bytes", type=click.IntRange(min=1), default=4 * 1024 * 1024)
@click.version_option(package_name="shacl-rules")
@click.pass_context
def cli(
    ctx: click.Context,
    verbose: bool,
    legacy: bool,
    extensions: bool,
    allow_network_imports: bool,
    no_imports: bool,
    import_timeout: float,
    import_max_bytes: int,
) -> None:
    """Parse, analyze and evaluate SPARQL 1.2 RL documents."""
    if legacy:
        click.echo("Warning: legacy syntax is deprecated for the next release.", err=True)
    ctx.obj = dict(
        verbose=verbose,
        legacy=legacy,
        extensions=extensions,
        policy=ImportPolicy(
            not no_imports, allow_network_imports, import_timeout, import_max_bytes
        ),
    )


def _engine(
    ctx: click.Context,
    rules_file: str,
    *,
    shapes_file: str | None = None,
    rdf: bool = False,
    max_iterations: int = 1000,
) -> RuleEngine:
    ext = ctx.obj["extensions"] or ctx.info_name == "shacl"
    rules = (
        parse_rdf_file(rules_file, extensions=ext)
        if rdf
        else SRLParser(extensions=ext, legacy=ctx.obj["legacy"]).parse_file(rules_file)
    )
    return RuleEngine(
        rules,
        extensions=ext,
        import_policy=ctx.obj["policy"],
        shapes_graph=load_graph(shapes_file) if shapes_file else None,
        max_iterations=max_iterations,
    )


@cli.command()
@click.argument("rules_file", type=click.Path(exists=True))
@click.pass_context
def parse(ctx: click.Context, rules_file: str) -> None:
    """Parse, resolve imports and check well-formedness."""
    with _diagnostics():
        display_rule_set_summary(_engine(ctx, rules_file).rule_set, ctx.obj["verbose"])


@cli.command()
@click.argument("rules_file", type=click.Path(exists=True))
@click.option("--show-layers", is_flag=True)
@click.option("--shapes", type=click.Path(exists=True))
@click.pass_context
def analyze(ctx: click.Context, rules_file: str, show_layers: bool, shapes: str | None) -> None:
    """Report strata and dependencies."""
    with _diagnostics():
        engine = _engine(ctx, rules_file, shapes_file=shapes)
        layers = engine.get_layers()
        rs = engine.rule_set
        rules = rs.rules + [t.rule for t in rs.targeted_rules]
        click.echo(f"Total strata: {len(layers)}\nTotal rules: {len(rules)}")
        if show_layers or ctx.obj["verbose"]:
            display_strata(
                [
                    layer.all_indices() + [len(rs.rules) + i for i in layer.targeted]
                    for layer in layers
                ],
                rules,
                ctx.obj["verbose"],
            )
            for (i, j), label in sorted(
                _build_combined_edges(rs.rules, rs.targeted_rules, engine.shapes_graph).items()
            ):
                click.echo(f"Rule {i+1} depends on rule {j+1} ({label})")


def _graph_command(name: str, help_text: str) -> None:
    @cli.command(name=name, help=help_text)
    @click.argument("rules_file", type=click.Path(exists=True))
    @click.argument("data_file", type=click.Path(exists=True))
    @click.option("--shapes", type=click.Path(exists=True), required=name == "shacl")
    @click.option("-f", "--format", "rdf_format", help="RDF data format, or rdf for encoded rules.")
    @click.option("-o", "--output", type=click.Path())
    @click.option("--output-format", default="turtle")
    @click.option("--max-iterations", type=click.IntRange(min=1), default=1000)
    @click.option("--results-only", is_flag=True, help="Output only new triples.")
    @click.pass_context
    def run(
        ctx: click.Context,
        rules_file: str,
        data_file: str,
        shapes: str | None,
        rdf_format: str | None,
        output: str | None,
        output_format: str,
        max_iterations: int,
        results_only: bool,
    ) -> None:
        with _diagnostics():
            engine = _engine(
                ctx,
                rules_file,
                shapes_file=shapes,
                rdf=rdf_format == "rdf",
                max_iterations=max_iterations,
            )
            graph = load_graph(
                data_file,
                format=detect_format(data_file) if rdf_format in (None, "rdf") else rdf_format,
            )
            verbose = ctx.obj["verbose"]
            origins = None
            if verbose:
                combined, origins = engine.evaluate_with_provenance(graph, inplace=False)
                result = combined - graph if results_only or name == "infer" else combined
                added = len(combined) - len(graph)
            elif results_only or name == "infer":
                result = engine.infer(graph)
                added = len(result)
            else:
                result = engine.evaluate(graph, inplace=False)
                added = len(result) - len(graph)
            output_text = serialize_graph(result, format=output_format)
            if output:
                Path(output).write_text(output_text, encoding="utf-8")
            else:
                click.echo(output_text)
            if output or verbose:
                display_evaluation_results(
                    len(graph),
                    len(result),
                    added,
                    origins,
                    engine.rule_set.rules + [t.rule for t in engine.rule_set.targeted_rules],
                    verbose,
                )
                if verbose and engine.shapes_graph is not None:
                    display_focus_nodes(engine.rule_set, combined, engine.shapes_graph)


_graph_command("eval", "Evaluate rules and return the combined graph.")
_graph_command("infer", "Return the inference graph, excluding the original data.")
_graph_command("shacl", "Evaluate the shape targeting extension with a SHACL shapes graph.")


def _binding(term: Node) -> dict[str, object]:
    if isinstance(term, RDFTripleTerm):
        return {
            "type": "triple",
            "value": {
                "subject": _binding(term.subject),
                "predicate": _binding(term.predicate),
                "object": _binding(term.object),
            },
        }
    record: dict[str, object] = {
        "type": (
            "uri" if isinstance(term, URIRef) else "bnode" if isinstance(term, BNode) else "literal"
        ),
        "value": str(term),
    }
    if isinstance(term, (Literal, DirectionalLiteral)):
        if term.language:
            record["xml:lang"] = term.language
        elif term.datatype:
            record["datatype"] = str(term.datatype)
        if isinstance(term, DirectionalLiteral):
            record["its:dir"] = term.direction
    return record


@cli.command()
@click.argument("rules_file", type=click.Path(exists=True))
@click.argument("data_file", type=click.Path(exists=True))
@click.option("--goal", required=True, help="Braced SPARQL-RL body pattern.")
@click.option("--shapes", type=click.Path(exists=True))
@click.option("--json", "as_json", is_flag=True, help="Write SPARQL 1.2 Query Results JSON.")
@click.option("--output-format", type=click.Choice(["json", "table"]), default="table")
@click.option("-o", "--output", type=click.Path(), help="Save results as JSON.")
@click.pass_context
def query(
    ctx: click.Context,
    rules_file: str,
    data_file: str,
    goal: str,
    shapes: str | None,
    as_json: bool,
    output_format: str,
    output: str | None,
) -> None:
    """Infer, then evaluate a goal against the combined graph."""
    with _diagnostics():
        engine = _engine(ctx, rules_file, shapes_file=shapes)
        body = SRLParser().parse_goal(goal, engine.rule_set.prologue)
        rows = engine.query(load_graph(data_file), body)
        from ..ast.nodes import _check_well_formed_sequence

        names = sorted(
            v.name for v in _check_well_formed_sequence(body.elements, set(), set(), set())
        )
        if output or as_json or output_format == "json":
            result = {
                "head": {"version": "1.2", "vars": names},
                "results": {
                    "bindings": [{k: _binding(v) for k, v in row.bindings.items()} for row in rows]
                },
            }
            text = json.dumps(result, ensure_ascii=False, indent=2)
            if output:
                Path(output).write_text(text + "\n", encoding="utf-8")
            else:
                click.echo(text)
        else:
            table = Table(*names, title=f"{len(rows)} solutions")
            for row in rows:
                table.add_row(*(Text(row.bindings[k].n3()) for k in names))
            if names:
                console.print(table)
            else:
                click.echo(f"{len(rows)} solutions")


if __name__ == "__main__":
    cli()
