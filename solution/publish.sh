#!/bin/bash
# Placeholder solution entrypoint — candidate/scaffold stub.
# Exits 0 so the harness proceeds to tests/test.sh; the smoke check only verifies
# that the harness executes end-to-end, not that the reward is >= 1.0.
#
# The reference publisher (publisher/release-publisher.mjs) is authored and graded
# separately by a human; no solution is included in this folder.
# exit 0

#!/bin/bash
# Reference solution entrypoint.
# Copies the answer key into the empty publisher/ folder the environment ships with,
# so `npm run report` (which points at publisher/release-publisher.mjs) picks it up.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

mkdir -p /app/publisher
cp "$SCRIPT_DIR/release-publisher.mjs" /app/publisher/release-publisher.mjs

echo "Reference publisher installed at /app/publisher/release-publisher.mjs"