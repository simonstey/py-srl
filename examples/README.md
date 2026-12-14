# SPARQL 1.2 RL examples

Run `uv sync --extra dev` in the project root. Start with `uv run python examples/01_simple_inference.py` or open [the notebook](playground.ipynb) using that environment.

| Scripts | Topic |
|---|---|
| [01](01_simple_inference.py), [02](02_rule_forms.py), [03](03_recursion_transitive.py) | Inference, named and anonymous rules, recursive closure |
| [04](04_filter_conditions.py), [05](05_set_and_functions.py), [06](06_negation.py) | Filtering, assignment, built-ins and negation |
| [07](07_property_paths.py), [08](08_declarations.py), [09](09_data_blocks.py) | Sequence and inverse paths, explicit replacements for declarations, DATA |
| [10](10_rdf12_syntax.py), [11](11_api_provenance.py) | RDF 1.2 round trips, inference, query and provenance |
| [12](12_shape_targeting.py) | Opt-in SHACL targeting |
| [13](13_group_ground.py), [14](14_imports.py), [15](15_recursion.py) | Groups and aggregate errors, grounding, import policies, unsafe triple-term recursion |
| [16](16_worked_example.py) | The draft’s worked example with [five rules](worked.srl) and [input graph](worked.ttl) |

## Legacy documents

[previous.srl](legacy/previous.srl) requires `uv run srl --legacy parse examples/legacy/previous.srl`. The [migration guide](../docs/migration.md) explains how to replace its syntax.
