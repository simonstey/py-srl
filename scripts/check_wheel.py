"""Install a wheel outside the checkout, then exercise its public API and CLI.

By default the wheel and source archive are built first. ``--dist`` checks prebuilt
artifacts instead, so a release tests the exact files it ships. ``--conformance`` also
runs the W3C suite with the isolated interpreter and writes the three reports, plus a
copy of the EARL report under the name used for the W3C submission.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]

CHECK = r"""
from itertools import product
from pathlib import Path
import sys
import srl
from srl import RuleEngine, SRLParser, load_graph, graphs_isomorphic, serialize_graph

package = Path(srl.__file__).resolve().parent
assert package.is_relative_to(Path(sys.prefix).resolve())
assert (package / "py.typed").is_file()
for legacy,extensions in product([False,True],repeat=2):
    parser=SRLParser(legacy=legacy,extensions=extensions)
    parser.parse("RULE {} WHERE GROUND { GROUP {} [] }")
engine=RuleEngine(SRLParser().parse_file("worked.srl"))
data=load_graph("worked.ttl")
assert len(engine.infer(data)) == 13
assert len(engine.query(data,"{ ?node :concerns ?component }")) == 3
facts=load_graph(data='PREFIX : <urn:x:> :a :b <<( :x :p "text"@en--ltr )>> .')
assert graphs_isomorphic(facts,load_graph(data=serialize_graph(facts)))
print("Installed", srl.__version__, package)
"""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, help="Check these prebuilt artifacts, do not build")
    parser.add_argument(
        "--conformance", type=Path, help="Run the W3C suite on the wheel and write reports here"
    )
    parser.add_argument("--expect-version", help="Fail unless the wheel has this version")
    args = parser.parse_args()
    with TemporaryDirectory() as temp:
        work = Path(temp)
        env = work / "venv"
        binary = env / ("Scripts" if os.name == "nt" else "bin")
        python = binary / ("python.exe" if os.name == "nt" else "python")
        cli = binary / ("srl.exe" if os.name == "nt" else "srl")
        dist = args.dist.resolve() if args.dist else work
        if not args.dist:
            subprocess.run(["uv", "build", "--out-dir", str(work)], cwd=ROOT, check=True)
        (archive,) = dist.glob("*.tar.gz")
        with tarfile.open(archive) as source:
            files = [Path(name).parts[1:] for name in source.getnames()]
            # Hatch includes the repository's root .gitignore in source distributions.
            unexpected = [
                path
                for path in files
                if path != (".gitignore",)
                and any(part.startswith(".") or part == "__pycache__" for part in path)
            ]
            assert not unexpected, f"Local state in source archive: {unexpected}"
            assert any(path[-1:] == ("manifest-sparql-rl.ttl",) for path in files)
            assert any(path[:2] == ("tests", "browser") for path in files)
        (wheel,) = dist.glob("*.whl")
        version = wheel.name.split("-")[1]
        if args.expect_version and version != args.expect_version:
            raise SystemExit(f"Wheel version {version} is not the expected {args.expect_version}")
        subprocess.run(["uv", "venv", "--python", sys.executable, str(env)], cwd=work, check=True)
        subprocess.run(
            ["uv", "pip", "install", "--python", str(python), str(wheel)], cwd=work, check=True
        )
        for file in ("worked.srl", "worked.ttl"):
            (work / file).write_bytes((ROOT / "examples" / file).read_bytes())
        subprocess.run([str(python), "-I", "-c", CHECK], cwd=work, check=True)
        rows = subprocess.check_output(
            [
                str(cli),
                "query",
                "worked.srl",
                "worked.ttl",
                "--goal",
                "{ ?n :concerns ?x }",
                "--json",
            ],
            cwd=work,
        )
        assert len(json.loads(rows)["results"]["bindings"]) == 3
        print("Clean wheel API and CLI checks passed")
        if args.conformance:
            out = args.conformance.resolve()
            out.mkdir(parents=True, exist_ok=True)
            # Isolated mode and a working directory outside the checkout: the suite can
            # only import the installed wheel, never the source tree.
            subprocess.run(
                [
                    str(python),
                    "-I",
                    str(ROOT / "tests/run_shacl_rules_tests.py"),
                    "-o",
                    str(out / "report.ttl"),
                    "--include-extensions",
                    "--include-legacy",
                ],
                cwd=work,
                check=True,
            )
            shutil.copyfile(out / "report.ttl", out / "shacl-rules-sparql-rl-earl.ttl")
            print(f"W3C suite passed against the installed wheel {version}")


if __name__ == "__main__":
    main()
