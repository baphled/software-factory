#!/bin/bash
# RETIRED 2026-11-30. The release path is now the FlowState repo's make targets
# (PLAN-SDLC-001 RELEASE3-RELEASE9, merged). This interim script no longer cuts releases.
set -euo pipefail
cat >&2 <<'MSG'
release.sh is retired. Cut a release from the FlowState worktree with:
  make release               # from the integration tip
  make release BOUNDARY=<sha> DRY_RUN=1   # dry-run an explicit boundary
  make release-restore RECORD=<dir>       # restore main protection from a record
The tool lives in scripts/release_*.py and is wired via the Makefile.
MSG
exit 1
