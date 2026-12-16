#!/usr/bin/env python3
"""Build a standalone executable zipapp at dist/harnessbell.pyz using stdlib zipapp."""
from __future__ import annotations

import argparse
import os
import shutil
import tempfile
import zipapp


def build_pyz(out_path: str | None = None) -> str:
    """Build standalone executable harnessbell.pyz and return its path."""
    repo_root = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    src_pkg = os.path.join(repo_root, "src", "harnessbell")
    if out_path is None:
        dist_dir = os.path.join(repo_root, "dist")
        out_path = os.path.join(dist_dir, "harnessbell.pyz")
    else:
        out_path = os.path.abspath(out_path)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)

    with tempfile.TemporaryDirectory() as staging:
        dst_pkg = os.path.join(staging, "harnessbell")
        shutil.copytree(
            src_pkg,
            dst_pkg,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"),
        )
        # Write __main__.py explicitly so integer exit codes from main() are
        # propagated via SystemExit instead of discarded by zipapp's wrapper.
        with open(os.path.join(staging, "__main__.py"), "w", encoding="utf-8") as f:
            f.write("from harnessbell.cli import main\n\nraise SystemExit(main())\n")
        zipapp.create_archive(
            source=staging,
            target=out_path,
            interpreter="/usr/bin/env python3",
            main=None,
            compressed=True,
        )

    os.chmod(out_path, 0o755)
    return out_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build standalone harnessbell.pyz zipapp.")
    parser.add_argument("--output", default=None, help="Output path (default: dist/harnessbell.pyz)")
    ns = parser.parse_args(argv)
    out_path = build_pyz(ns.output)
    print(out_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
