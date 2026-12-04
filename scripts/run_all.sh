#!/bin/sh
set -e
echo "== Test suite =="
uv run --frozen --no-sync pytest -q
echo "== Sample run =="
uv run --frozen --no-sync python -m bondengine run --data data/sample --out out
