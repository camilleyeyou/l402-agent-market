#!/usr/bin/env bash
# Regenerate the hashed locks for the buyer agent (linux, CPython 3.12, the
# Docker image's platform). Every package is pinned with all its file hashes.
# Packages must be at least two weeks old (EXCLUDE_NEWER), except l402sdk,
# which is pinned to the version vetted in docs/decisions.md question 2.
# After running, check that the l402sdk hashes still match
# requirements-l402.txt:  ./lock.sh --check
set -euo pipefail
cd "$(dirname "$0")"
EXCLUDE_NEWER="${EXCLUDE_NEWER:-2026-11-18T00:00:00Z}"
compile() {
  uv pip compile "$1" -o "$2" --quiet --no-annotate --generate-hashes \
    --python-version 3.12 --python-platform x86_64-unknown-linux-gnu \
    --exclude-newer "$EXCLUDE_NEWER" \
    --exclude-newer-package "l402sdk=2026-12-02T00:00:00Z" \
    --custom-compile-command "buyer-agent/lock.sh"
}
if [ "${1:-}" != "--check" ]; then
  compile requirements.in requirements.txt
  compile requirements-dev.in requirements-dev.txt
fi
# The l402sdk block in the lock must carry exactly the hashes of the vetted pin.
hashes() { awk '/^l402sdk==/{f=1} f&&/--hash/{print $1} f&&!/\\$/{f=0}' "$1" | sed 's/--hash=//' | sort; }
if diff <(hashes requirements-l402.txt) <(hashes requirements.txt) >/dev/null; then
  echo "l402sdk hashes match requirements-l402.txt ($(hashes requirements.txt | wc -l | tr -d ' ') hashes)"
else
  echo "l402sdk hashes DIFFER from requirements-l402.txt" >&2
  diff <(hashes requirements-l402.txt) <(hashes requirements.txt) >&2 || true
  exit 1
fi
