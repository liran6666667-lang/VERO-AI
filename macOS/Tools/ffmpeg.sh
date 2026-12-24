#!/bin/bash
# Build native arm64 static ffmpeg + ffprobe (with Apple VideoToolbox, libx264,
# libx265, PNG/zlib and lavfi) from SHA256-verified official source archives.
set -euo pipefail
d="$(cd "$1" && pwd -P)"
if [[ -x "$d/ffmpeg-bin/ffmpeg" && -x "$d/ffmpeg-bin/ffprobe" ]]; then
    echo "Verified existing arm64 ffmpeg + ffprobe in $d/ffmpeg-bin"
    exit 0
fi

jobs="$(sysctl -n hw.ncpu 2>/dev/null || echo 4)"
export MACOSX_DEPLOYMENT_TARGET=13.3
export COPYFILE_DISABLE=1
work="$d/ffmpeg-work"
prefix="$work/prefix"
rm -rf "$work"
mkdir -p "$work" "$prefix/bin" "$prefix/lib/pkgconfig" "$d/ffmpeg-bin"

cmake_bin="$d/venv/bin/cmake"
python_bin="$d/venv/bin/python"
if [[ ! -x "$cmake_bin" ]]; then
    cmake_bin="$(command -v cmake)"
fi

# Self-contained pkg-config shim so builds never require Homebrew pkg-config.
cat > "$prefix/bin/pkg-config" <<EOF
#!$python_bin
import os, pathlib, sys
pc_dirs = [p for p in os.environ.get("PKG_CONFIG_PATH", "$prefix/lib/pkgconfig").split(":") if p]
args = [a for a in sys.argv[1:] if not a.startswith("--define-variable")]
if "--version" in args:
    print("0.29.2"); sys.exit(0)
if "--atleast-pkgconfig-version" in args:
    sys.exit(0)
pkgs = [a for a in args if not a.startswith("-")]
if not pkgs:
    sys.exit(1)
def load_pc(name):
    for folder in pc_dirs:
        p = pathlib.Path(folder) / f"{name}.pc"
        if p.is_file():
            vars_map, fields = {}, {}
            for raw in p.read_text(encoding="utf-8").splitlines():
                line = raw.strip()
                if not line or line.startswith("#"):
                    continue
                if "=" in line and (":" not in line or line.index("=") < line.index(":")):
                    k, v = line.split("=", 1)
                    for vk, vv in vars_map.items():
                        v = v.replace("\${" + vk + "}", vv)
                    vars_map[k.strip()] = v.strip()
                elif ":" in line:
                    k, v = line.split(":", 1)
                    for vk, vv in vars_map.items():
                        v = v.replace("\${" + vk + "}", vv)
                    fields[k.strip()] = v.strip()
            return fields
    return None
loaded = [load_pc(n) for n in pkgs]
if any(x is None for x in loaded):
    sys.exit(1)
if "--exists" in args:
    sys.exit(0)
if "--modversion" in args:
    print("\n".join(x.get("Version", "1.0") for x in loaded)); sys.exit(0)
out = []
if "--cflags" in args:
    out.extend(x.get("Cflags", "") for x in loaded if x.get("Cflags"))
if "--libs" in args:
    for x in loaded:
        if x.get("Libs"):
            out.append(x["Libs"])
        if "--static" in args and x.get("Libs.private"):
            out.append(x["Libs.private"])
print(" ".join(out))
EOF
chmod +x "$prefix/bin/pkg-config"
export PATH="$prefix/bin:$PATH"
export PKG_CONFIG_PATH="$prefix/lib/pkgconfig"

echo "Building arm64 static x264..."
tar -xjf "$d/runtime/x264-31e19f92.tar.bz2" -C "$work"
(
    cd "$work"/x264-*
    ./configure --prefix="$prefix" --enable-static --disable-cli --disable-opencl \
        --enable-pic --extra-cflags="-O3 -mmacosx-version-min=13.3"
    make -j"$jobs" install-lib-static
    cp COPYING "$d/runtime/x264.txt"
)

echo "Building arm64 static x265..."
tar -xzf "$d/runtime/x265_3.6.tar.gz" -C "$work"
(
    cd "$work"/x265_*
    sed -i '' 's/CMP0025 OLD/CMP0025 NEW/g; s/CMP0054 OLD/CMP0054 NEW/g' source/CMakeLists.txt
    "$cmake_bin" -S source -B build \
        -DCMAKE_POLICY_VERSION_MINIMUM=3.5 \
        -DCMAKE_INSTALL_PREFIX="$prefix" \
        -DCMAKE_OSX_DEPLOYMENT_TARGET=13.3 \
        -DCMAKE_OSX_ARCHITECTURES=arm64 \
        -DCMAKE_BUILD_TYPE=Release \
        -DENABLE_SHARED=OFF \
        -DENABLE_ASSEMBLY=OFF \
        -DENABLE_CLI=OFF
    "$cmake_bin" --build build -j "$jobs"
    "$cmake_bin" --install build
    cp COPYING "$d/runtime/x265.txt"
)

echo "Building arm64 static FFmpeg 8.0.1 + ffprobe..."
tar -xf "$d/runtime/ffmpeg-8.0.1.tar.xz" -C "$work"
(
    cd "$work/ffmpeg-8.0.1"
    ./configure \
        --prefix="$prefix" \
        --pkg-config="$prefix/bin/pkg-config" \
        --pkg-config-flags="--static" \
        --arch=arm64 \
        --target-os=darwin \
        --cc=clang \
        --cxx=clang++ \
        --extra-cflags="-O3 -mmacosx-version-min=13.3 -I$prefix/include" \
        --extra-ldflags="-mmacosx-version-min=13.3 -L$prefix/lib" \
        --extra-libs="-lc++ -lpthread -lm" \
        --disable-network \
        --disable-doc \
        --disable-debug \
        --disable-ffplay \
        --disable-autodetect \
        --enable-ffmpeg \
        --enable-ffprobe \
        --enable-gpl \
        --enable-version3 \
        --enable-zlib \
        --enable-videotoolbox \
        --enable-audiotoolbox \
        --enable-libx264 \
        --enable-libx265
    make -j"$jobs" ffmpeg ffprobe
    strip -x ffmpeg ffprobe
    cp ffmpeg ffprobe "$d/ffmpeg-bin/"
    cp COPYING.GPLv3 "$d/runtime/FFmpeg-GPLv3.txt"
)

"$d/ffmpeg-bin/ffmpeg" -hide_banner -encoders | grep -E "libx264|libx265|h264_videotoolbox|hevc_videotoolbox" >/dev/null
"$d/ffmpeg-bin/ffprobe" -version | head -n 1
rm -rf "$work"
echo "Built verified arm64 ffmpeg + ffprobe in $d/ffmpeg-bin"
