#!/bin/bash
# new-project.sh NAME [--root DIR] [--owner OWNER] [--stack a,b] [--public|--private] [--dry-run]: make a project the
# factory's way, offline. The work is pipeline/new_project.py (its docstring says what is made and the exit codes).
set -euo pipefail
here=$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")
exec python3 -B "$here/new_project.py" "$@"
