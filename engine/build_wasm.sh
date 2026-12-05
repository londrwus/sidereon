#!/usr/bin/env bash
# Builds the WebAssembly engine into frontend/src/wasm/sidereon_engine (ES module for Vite, `--target web`).
# Needs: rustup target add wasm32-unknown-unknown; cargo install wasm-bindgen-cli --version 0.2.130 --locked
# (the CLI version must equal the wasm-bindgen crate pinned in Cargo.toml). wasm-opt is used when on PATH.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
out="${1:-$here/../frontend/src/wasm/sidereon_engine}"

cargo build --manifest-path "$here/Cargo.toml" --target wasm32-unknown-unknown --profile wasm-release \
  --no-default-features --features wasm
wasm-bindgen "$here/target/wasm32-unknown-unknown/wasm-release/sidereon_engine.wasm" \
  --target web --out-dir "$out" --out-name sidereon_engine
if command -v wasm-opt >/dev/null 2>&1; then
  wasm-opt -O3 "$out/sidereon_engine_bg.wasm" -o "$out/sidereon_engine_bg.wasm"
fi
version="$(grep -m1 '^version' "$here/Cargo.toml" | cut -d'"' -f2)"
cat > "$out/package.json" <<EOF
{
  "name": "sidereon-engine-wasm",
  "version": "$version",
  "type": "module",
  "main": "sidereon_engine.js",
  "types": "sidereon_engine.d.ts",
  "sideEffects": false,
  "files": ["sidereon_engine.js", "sidereon_engine.d.ts", "sidereon_engine_bg.wasm", "sidereon_engine_bg.wasm.d.ts"]
}
EOF
ls -l "$out"
