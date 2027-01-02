"""Double-click on Windows to open the companion without a command window."""

import sys

from aa_cli.launcher import ROOT, open_companion

if __name__ == "__main__":
    open_companion(ROOT, sys.argv[1:])
