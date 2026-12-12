#!/bin/bash
# Pre-deploy check (issue #52, AI-R1.1): migrate a site, clear its cache,
# then verify the migrated schema (Prescription Scan.scan_status options,
# Pharmacy Settings fields, Item custom fields) before deploying code.
#
# Usage:
#   ./scripts/pre_deploy_check.sh <site>
#   SITE=pharma.localhost ./scripts/pre_deploy_check.sh
set -euo pipefail

SITE="${1:-${SITE:-}}"
if [[ -z "$SITE" ]]; then
	echo "Usage: $0 <site>   (or set SITE=<site>)" >&2
	exit 1
fi

bench --site "$SITE" migrate
bench --site "$SITE" clear-cache
bench --site "$SITE" execute pharma_supply_chain.setup.run_pre_deploy_check

echo "Pre-deploy check passed for site: $SITE"
