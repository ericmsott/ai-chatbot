#!/bin/sh
set -eu

python -m pipeline.product_embeddings
python -m pipeline.utils.docling
exec "$@"
