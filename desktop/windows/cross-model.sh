#!/bin/bash
# Cross-compile on macOS using LLVM-MinGW and rustup's GNU Windows target.
set -eu
cd "$(dirname "$0")/../.."
: "${LLVM_MINGW:?Supply the extracted LLVM-MinGW directory}"
export PATH="$LLVM_MINGW/bin:$PATH"
libs=$(mktemp -d)
trap 'rm -rf "$libs"' EXIT
ln -s "$LLVM_MINGW"/lib/clang/*/lib/windows/libclang_rt.builtins-x86_64.a "$libs/libgcc.a"
ln -s "$LLVM_MINGW/x86_64-w64-mingw32/lib/libunwind.a" "$libs/libgcc_eh.a"
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER=x86_64-w64-mingw32-clang
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS="-Lnative=$libs"
cargo build --target x86_64-pc-windows-gnu --locked --release
