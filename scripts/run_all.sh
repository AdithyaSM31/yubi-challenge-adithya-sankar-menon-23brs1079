#!/bin/sh
set -e
echo "== Test suite =="
uv run --frozen pytest -q
