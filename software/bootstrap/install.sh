#!/bin/bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
[[ ${1:-} == --confirm-test-media && $# == 1 ]] || {
    echo 'Usage: sudo bash install.sh --confirm-test-media' >&2; exit 2;
}
for stage in scripts/00-preflight.sh scripts/10-dependencies.sh scripts/20-payload.sh scripts/30-services.sh scripts/35-desktop.sh scripts/40-hotspot.sh; do
    bash "$stage"
done
touch /var/lib/survival-kit-bootstrap/review-installed
rm -f -- /var/lib/survival-kit-bootstrap/review-installing
echo 'Installation stages completed. Run: sudo bash scripts/90-verify.sh'
