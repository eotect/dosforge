#!/usr/bin/env python
"""dosforge CLI entry point (contract §10, §16).

Thin wrapper - the actual CLI logic lives in dosforge.cli_entry.
"""
from __future__ import annotations

import sys
from pathlib import Path

# Ensure the package root is on sys.path when run as a script
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dosforge.cli_entry import main

if __name__ == "__main__":
    sys.exit(main())