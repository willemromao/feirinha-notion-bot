#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
python -m ruff check .
python -m unittest discover -s tests -p 'test*.py'
