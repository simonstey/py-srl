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
SUITE = "shacl12-test-suite/tests/sparql-rl"
REVISION = "f8f2489a46b16bb4ea799b40c4c9b09acbdfff60"
SPEC = ["sparql12-rl/" + name for name in ("index.html", "sparql-rl-grammar.bnf", "CHANGES.md")]


def snapshot(repo: Path, revision: str) -> dict[str, bytes]:
    archive = subprocess.check_output(
        ["git", "-C", str(repo), "archive", "--format=tar", revision, SUITE, *SPEC]
    )
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        return {item.name: tar.extractfile(item).read() for item in tar if item.isfile()}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path, nargs="?", default=ROOT.parent / "data-shapes")
    parser.add_argument(
        "--write", action="store_true", help="Replace mirror with the reviewed revision"
    )
    parser.add_argument("--compare", help="Compare a different upstream commit without writing")
    args = parser.parse_args()
    if args.write and args.compare:
        parser.error("Change REVISION explicitly to update the baseline")
    files = snapshot(args.repo, args.compare or REVISION)
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in sorted(files.items())}
    path = ROOT / "tests/w3c-baseline.json"
    old = json.loads(path.read_text()) if path.exists() else {}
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
            target = ROOT / "tests" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    path.write_text(
        json.dumps(
            dict(
                upstream="https://github.com/w3c/data-shapes",
                revision=REVISION,
                synchronized=str(date.today()),
                license="https://www.w3.org/copyright/software-license-2023/",
                sha256=hashes,
            ),
            indent=2,
        )
        + "\n",
        encoding="utf8",
    )


if __name__ == "__main__":
    main()
