"""Run the same command-line entry point for python -m aa_cli and the installed launcher."""

import sys

try:
    from .cli import main
except (ImportError, OSError) as error:
    # A broken install can fail before cli.main has a chance to log
    # anything. A windowless interpreter has no terminal for a traceback.
    if sys.stderr is not None or "--gui" not in sys.argv:
        raise
    from .launcher import show_error

    show_error(error)
    raise SystemExit(2) from error

if __name__ == "__main__":
    raise SystemExit(main())
