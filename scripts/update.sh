#!/usr/bin/env bash
# Fetch the FIA documents for one or more seasons, read the decisions, rebuild the site data.
# Usage: bash scripts/update.sh            (2025 and 2026)
#        bash scripts/update.sh 2026       (one season)
# Polite on purpose: one request every 1.5 s, PDFs cached, so a second run only fetches what's new.
# A full first run for both seasons takes roughly 20-30 minutes.
set -euo pipefail
cd "$(dirname "$0")/.."
command -v pdftotext >/dev/null || { echo "needs pdftotext: brew install poppler (Mac) or apt install poppler-utils"; exit 1; }
seasons=("$@")
[ ${#seasons[@]} -eq 0 ] && seasons=(2025 2026)
for s in "${seasons[@]}"; do
  echo "== $s"
  python3 -m sr.fetch --season "$s" --pdfs
done
python3 -m sr.build
python3 -m unittest -q tests.test_all
echo "Done. Check the site: python3 -m http.server -d docs, then open http://localhost:8000"
