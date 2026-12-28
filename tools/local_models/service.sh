#!/bin/sh
# Starts one foreground inference process. Use one shell per service.
set -eu
cd "$(dirname "$0")"
mkdir -p .local
cd .local
umask 077
mkdir -p cache/home cache/tmp
case "${1:-}" in
    chat)
        set -- --port 18088 --model weights/qwen3.gguf --alias qwen3-4b-instruct-2507 \
            --ctx-size 16384 --threads 4 --threads-batch 4 --parallel 1 --gpu-layers auto
        ;;
    chat-cpu)
        set -- --port 18088 --model weights/qwen3.gguf --alias qwen3-4b-instruct-2507 \
            --ctx-size 16384 --threads 4 --threads-batch 4 --parallel 1 \
            --gpu-layers 0 --device none --fit off --no-op-offload
        ;;
    embed)
        set -- --port 18089 --model weights/bge.gguf --alias bge-small-zh-v1.5 \
            --ctx-size 2048 --threads 2 --threads-batch 2 --parallel 4 --gpu-layers 0 --device none --fit off --no-op-offload \
            --embeddings --pooling cls --embd-normalize 2 --batch-size 512 --ubatch-size 512
        ;;
    *) echo "Usage: $0 chat|embed|chat-cpu" >&2; exit 64 ;;
esac
exec env -i PATH=/usr/bin:/bin HOME="$PWD/cache/home" TMPDIR="$PWD/cache/tmp/" \
    XDG_CACHE_HOME="$PWD/cache" LC_ALL=en_US.UTF-8 \
    ./runtime/llama-server --offline --host 127.0.0.1 --no-ui --no-slots \
    --no-cache-prompt --cache-ram 0 --threads-http 3 --timeout 90 \
    --cors-origins localhost --no-cors-credentials --log-colors off "$@"
