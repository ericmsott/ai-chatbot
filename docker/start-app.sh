#!/bin/sh
set -eu

python -m pipeline.utils.docling
exec "$@"
