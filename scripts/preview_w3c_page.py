"""Serve the W3C SPARQL-RL report page locally with this project's EARL report.

The page, its script and the test suite come from a w3c/data-shapes checkout. They are
read from git objects, so the working tree of that checkout is not touched. The report
is added under the name used for the W3C submission, and the folder is served on
localhost. Open the printed address to see the report as the working group will.
"""

import argparse
import functools
import http.server
import io
import shutil
import subprocess
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
SUITE = "shacl12-test-suite"
PAGE = [f"{SUITE}/reports-srl.html", f"{SUITE}/reports-srl.js", f"{SUITE}/tests/sparql-rl"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path, nargs="?", default=ROOT.parent / "data-shapes")
    parser.add_argument("--revision", default="origin/gh-pages", help="Upstream commit to show")
    parser.add_argument("--report", type=Path, default=ROOT / "report.ttl")
    parser.add_argument(
        "--others", action="store_true", help="Also show the reports already filed upstream"
    )
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    paths = PAGE + ([f"{SUITE}/reports/sparql-rl"] if args.others else [])
    archive = subprocess.check_output(
        ["git", "-C", str(args.repo), "archive", "--format=tar", args.revision, *paths]
    )
    with TemporaryDirectory() as temp:
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            tar.extractall(temp, filter="data")
        site = Path(temp) / SUITE
        reports = site / "reports/sparql-rl"
        reports.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(args.report, reports / "shacl-rules-sparql-rl-earl.ttl")
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(site))
        with http.server.ThreadingHTTPServer(("127.0.0.1", args.port), handler) as server:
            print(f"http://127.0.0.1:{args.port}/reports-srl.html  (Ctrl+C to stop)", flush=True)
            server.serve_forever()


if __name__ == "__main__":
    main()
