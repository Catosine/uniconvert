"""Enable ``python -m agilent_raw``."""

import sys

from agilent_raw.cli import main

if __name__ == "__main__":
    sys.exit(main())
