#!/bin/bash
# Build the same pinned MuJoCo engine for x64 CPUs without AVX.
set -eu
src=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$1"
cd "$1"
export PATH="$LLVM_MINGW/bin:$PATH"
if [ ! -f mj.tar.gz ]; then
  curl -fsSL https://codeload.github.com/google-deepmind/mujoco/tar.gz/refs/tags/4.1.0 -o mj.tar.gz
fi
echo '9d99e3066fa5901b6cdaf98efd768779b1f6fff18d2f4765ee30f8e2f374b59e  mj.tar.gz' | shasum -a 256 -c -
tar -xzf mj.tar.gz
cmake -G Ninja -S mujoco-4.1.0 -B mjout \
  -DCMAKE_SYSTEM_NAME=Windows -DCMAKE_SYSTEM_PROCESSOR=x86_64 \
  -DCMAKE_C_COMPILER=x86_64-w64-mingw32-clang -DCMAKE_CXX_COMPILER=x86_64-w64-mingw32-clang++ \
  -DCMAKE_RC_COMPILER=x86_64-w64-mingw32-windres -DCMAKE_BUILD_TYPE=Release \
  -DMUJOCO_ENABLE_AVX=OFF -DMUJOCO_ENABLE_AVX_INTRINSICS=OFF \
  -DMUJOCO_BUILD_EXAMPLES=OFF -DMUJOCO_BUILD_TESTS=OFF -DMUJOCO_BUILD_SIMULATE=OFF \
  -DMUJOCO_TEST_PYTHON_UTIL=OFF -DCMAKE_INTERPROCEDURAL_OPTIMIZATION=OFF \
  -DCMAKE_SHARED_LINKER_FLAGS=-static -DCMAKE_POLICY_VERSION_MINIMUM=3.5 \
  -DCMAKE_C_FLAGS=-Wno-error=unused-but-set-global
cmake --build mjout --target mujoco -j 6
mkdir -p portable
cp mjout/bin/libmujoco.dll portable/
x86_64-w64-mingw32-clang -Imujoco-4.1.0/include -O2 -shared "$src/motion.c" \
  mjout/lib/libmujoco.dll.a -o portable/fields.dll -static
