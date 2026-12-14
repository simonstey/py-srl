"""Compare or refresh the pinned W3C fixtures from a data-shapes Git checkout."""

import argparse
import hashlib
import io
import json
import subprocess
import tarfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "tests/w3c-baseline.json"
SUITE = "shacl12-test-suite/tests/sparql-rl"
SPEC = ["sparql12-rl/" + name for name in ("index.html", "sparql-rl-grammar.bnf", "CHANGES.md")]


def resolve(repo: Path, revision: str) -> str:
    """Return the full commit hash, so the baseline never records a moving name."""
    return subprocess.check_output(
        ["git", "-C", str(repo), "rev-parse", "--verify", revision + "^{commit}"], text=True
    ).strip()


def snapshot(repo: Path, revision: str) -> dict[str, bytes]:
    archive = subprocess.check_output(
        ["git", "-C", str(repo), "archive", "--format=tar", revision, SUITE, *SPEC]
    )
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        return {item.name: tar.extractfile(item).read() for item in tar if item.isfile()}


def entry_counts(manifest: Path) -> dict[str, int]:
    """Count manifest entries per folder, in include order.

    This is the only part that needs rdflib, so comparing stays standard-library only.
    """
    from rdflib import BNode, Graph, Namespace

    mf = Namespace("http://www.w3.org/2001/sw/DataAccess/tests/test-manifest#")
    counts: dict[str, int] = {}
    pending = [manifest]
    while pending:
        current = pending.pop(0)
        graph = Graph().parse(current, format="turtle")
        for includes in graph.objects(None, mf.include):
            items = graph.items(includes) if isinstance(includes, BNode) else [includes]
            pending.extend(Path.from_uri(str(item)) for item in items)
        size = sum(len(list(graph.items(entries))) for entries in graph.objects(None, mf.entries))
        if size:
            counts[current.parent.name] = size
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path, nargs="?", default=ROOT.parent / "data-shapes")
    parser.add_argument("--write", action="store_true", help="Replace the mirror and the baseline")
    parser.add_argument("--revision", help="Reviewed upstream commit to pin, with --write")
    parser.add_argument("--compare", help="Compare a different upstream commit without writing")
    args = parser.parse_args()
    if args.compare and (args.write or args.revision):
        parser.error("--compare only reports differences. Use --write --revision to update")
    if args.revision and not args.write:
        parser.error("--revision requires --write")
    old = json.loads(BASELINE.read_text(encoding="utf8")) if BASELINE.exists() else {}
    target = args.compare or args.revision or old.get("revision")
    if not target:
        parser.error("No pinned revision yet. Pass --write --revision")
    revision = resolve(args.repo, target)
    print("pinned", old.get("revision", "-"), "compared", revision)
    files = snapshot(args.repo, revision)
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in sorted(files.items())}
    previous = old.get("sha256", {})
    changed = False
    for name in sorted(hashes.keys() | previous.keys()):
        if hashes.get(name) != previous.get(name):
            print(
                "added" if name not in previous else "removed" if name not in hashes else "changed",
                name,
                previous.get(name, "-"),
                "->",
                hashes.get(name, "-"),
            )
            changed = True
    if not args.write:
        raise SystemExit(int(changed))
    dest = ROOT / "tests" / SUITE
    for local in dest.rglob("*"):
        if local.is_file() and local.relative_to(ROOT / "tests").as_posix() not in files:
            local.unlink()
    for name, data in files.items():
        if name.startswith(SUITE + "/"):
            target_file = ROOT / "tests" / name
            target_file.parent.mkdir(parents=True, exist_ok=True)
            target_file.write_bytes(data)
    BASELINE.write_text(
        json.dumps(
            dict(
                upstream="https://github.com/w3c/data-shapes",
                revision=revision,
                synchronized=str(date.today()),
                license="https://www.w3.org/copyright/software-license-2023/",
                files=sum(name.startswith(SUITE + "/") for name in files),
                entries=entry_counts(dest / "manifest-sparql-rl.ttl"),
                sha256=hashes,
            ),
            indent=2,
        )
        + "\n",
        encoding="utf8",
    )


if __name__ == "__main__":
    main()
