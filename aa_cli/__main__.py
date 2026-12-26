"""Run the same command-line entry point for python -m aa_cli and the installed launcher."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
