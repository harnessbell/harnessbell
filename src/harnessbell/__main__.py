"""Entrypoint for `python -m harnessbell` and standalone `.pyz` execution."""
import sys

from harnessbell.cli import main

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
