#!/bin/sh
# Install repo-tracked git hooks into this clone (run once per clone).
# The remote is PUBLIC — the pre-push secret scan must be active everywhere.
set -eu
cd "$(dirname "$0")/.."
chmod +x docker/git-hooks/pre-push
ln -sf ../../docker/git-hooks/pre-push .git/hooks/pre-push
echo "pre-push secret-scan hook installed -> .git/hooks/pre-push"