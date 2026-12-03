#!/bin/sh
set -e
echo "== Test suite =="
uv run --frozen --no-sync pytest -q
