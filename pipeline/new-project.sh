#!/bin/bash
# new-project.sh NAME --evidence-root DIR [--evidence-tree NAME] [--root DIR] [--owner OWNER] [--stack a,b] [--origin URL] [--public|--private] [--dry-run] | --check DIR: make
# a project the factory's way, offline unless --origin names a remote. The work is pipeline/new_project.py (its docstring says what is made and the exit codes).
set -euo pipefail
here=$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")
exec python3 -B "$here/new_project.py" "$@"
