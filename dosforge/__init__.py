"""dosforge — Forge DOS programs on modern platforms."""

__all__ = ["main"]
__version__ = "0.1.0"

# Implementation is in cli_entry.py; imported by __main__.py when run as module
# This __init__ avoids importing submodules to prevent double-import warning