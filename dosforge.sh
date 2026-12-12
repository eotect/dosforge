#!/usr/bin/env bash
# dosforge.sh - Run dosforge from project source tree without changing CWD
# Usage: ./dosforge.sh [args...]

# Get the directory of this script (project root) - works from any directory
# Use pwd -W to get Windows-style path in Git Bash/MSYS
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -W)"

# Use the project's venv python if available, otherwise fallback to python
if [ -f "${SCRIPT_DIR}/.venv/Scripts/python.exe" ]; then
    PYTHON="${SCRIPT_DIR}/.venv/Scripts/python.exe"
elif [ -f "${SCRIPT_DIR}/.venv/bin/python" ]; then
    PYTHON="${SCRIPT_DIR}/.venv/bin/python"
else
    PYTHON="python"
fi

# Run dosforge as module (avoids double-import warning from -m)
# Add project root to PYTHONPATH so dosforge package is importable from any CWD
export PYTHONPATH="${SCRIPT_DIR}:${PYTHONPATH}"
"${PYTHON}" -m dosforge "$@"