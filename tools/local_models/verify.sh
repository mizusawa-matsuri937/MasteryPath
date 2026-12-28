#!/bin/sh
# Public file digests from the Hugging Face model metadata and GitHub releases API.
set -eu
cd "$(dirname "$0")"
mkdir -p .local
cd .local
shasum -a 256 -c <<'EOF'
3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597  weights/qwen3.gguf
fb427cec41ab9f33b0be11c321cf532b4e469b486a2db37fcaff3ae5c09f313d  cache/llama.tar.gz
ab9b81d9cd329c712eee379cf0068eabe6a5e2a01d0def61535eba9384085e2c  weights/bge.gguf
EOF
