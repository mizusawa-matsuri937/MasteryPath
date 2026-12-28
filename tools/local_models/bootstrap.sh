#!/bin/sh
# Recreate this offline model lab on a clean macOS Apple Silicon machine.
set -eu
cd "$(dirname "$0")"
mkdir -p .local
cd .local
umask 077
[ "$(uname -s)" = Darwin ] && [ "$(uname -m)" = arm64 ] || { echo 'Need macOS arm64.' >&2; exit 2; }
mkdir -p cache/home cache/tmp weights logs
fetch() {
  target=$1
  size=$2
  sha=$3
  url=$4
  if [ -e "$target" ]; then
    printf '%s  %s\n' "$sha" "$target" | shasum -a 256 -c -
    return
  fi
  echo "Downloading $target"
  partial="$target.part"
  if [ ! -e "$partial" ] || [ "$(wc -c < "$partial")" -lt "$size" ]; then
    curl -q -fLsS --proto '=https' --proto-redir '=https' --connect-timeout 20 \
      --max-filesize "$size" --speed-limit 1024 --speed-time 90 --continue-at - \
      --output "$partial" "$url"
  fi
  [ "$(wc -c < "$partial")" -eq "$size" ] || { echo "Unexpected size for $partial" >&2; exit 1; }
  printf '%s  %s\n' "$sha" "$partial" | shasum -a 256 -c -
  mv "$partial" "$target"
}
fetch cache/llama.tar.gz 17926853 fb427cec41ab9f33b0be11c321cf532b4e469b486a2db37fcaff3ae5c09f313d \
  'https://github.com/ggml-org/llama.cpp/releases/download/b13743/llama-b13743-bin-macos-arm64.tar.gz'
fetch weights/bge.gguf 47886240 ab9b81d9cd329c712eee379cf0068eabe6a5e2a01d0def61535eba9384085e2c \
  'https://huggingface.co/CompendiumLabs/bge-small-zh-v1.5-gguf/resolve/5bf683e6a1bd454bbb60ba051088c50731d63fcb/bge-small-zh-v1.5-f16.gguf'
fetch weights/qwen3.gguf 2497281120 3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597 \
  'https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/resolve/a06e946bb6b655725eafa393f4a9745d460374c9/Qwen3-4B-Instruct-2507-Q4_K_M.gguf'
if [ ! -x runtime/llama-server ]; then
  mkdir -p runtime
  tar -xzf cache/llama.tar.gz -C runtime --strip-components 1
fi
echo "Files ready. Run ./service.sh embed and ./service.sh chat in separate terminal windows."
