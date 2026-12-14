"""Bundle the companion checkout for offline reports, with dependency notices."""

import json
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = ROOT.parent / "shacl-rules"
PACKAGE = WORKSPACE / "packages/srl-engine"


def main() -> None:
    package = json.loads((PACKAGE / "package.json").read_text(encoding="utf8"))
    destination = ROOT / "tests/browser" / f"srl-engine@{package['version']}.mjs"
    esbuild = WORKSPACE / "node_modules/.bin" / ("esbuild.cmd" if os.name == "nt" else "esbuild")
    with TemporaryDirectory() as directory:
        meta = Path(directory) / "meta.json"
        js = Path(directory) / "engine.mjs"
        subprocess.run(
            [
                str(esbuild),
                "src/index.ts",
                "--bundle",
                "--platform=browser",
                "--format=esm",
                "--minify",
                f"--outfile={js}",
                f"--metafile={meta}",
            ],
            cwd=PACKAGE,
            check=True,
        )
        metadata = json.loads(meta.read_text(encoding="utf8"))
        notices = {}
        for name in metadata["inputs"]:
            source = (PACKAGE / name).resolve()
            for parent in source.parents:
                manifest = parent / "package.json"
                if not manifest.is_file():
                    continue
                info = json.loads(manifest.read_text(encoding="utf8"))
                if "name" not in info:
                    continue
                label = info["name"] + "@" + info.get("version", "")
                license_dirs = [parent, WORKSPACE] if parent == PACKAGE else [parent]
                files = [
                    p
                    for folder in license_dirs
                    for p in folder.iterdir()
                    if p.name.lower().startswith(("license", "licence", "copying", "notice"))
                    and p.is_file()
                ]
                if not files:
                    print("No separate notice", label, info.get("license"))
                notices[label] = "\n".join(
                    [info.get("license", "")]
                    + [p.read_text(encoding="utf8", errors="replace") for p in sorted(files)]
                )
                break
        notice = "\n\n".join(name + "\n" + text for name, text in sorted(notices.items()))
        destination.parent.mkdir(exist_ok=True)
        destination.write_bytes(
            js.read_bytes() + b"\n/*!\n" + notice.replace("*/", "* /").encode() + b"\n*/\n"
        )
        print(destination, len(notices), "packages")


if __name__ == "__main__":
    main()
