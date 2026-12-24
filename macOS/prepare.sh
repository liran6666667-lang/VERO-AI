#!/bin/bash
# Prepare a dedicated local build directory for build.sh. No PyTorch runtime
# or conversion checkpoints are copied to VERO.app.
set -euo pipefail
if [[ $# -lt 1 || $# -gt 2 || -z "${1:-}" || ( $# -eq 2 && "$2" != --check ) ]]; then
    echo "Usage: bash macOS/prepare.sh /absolute/build/directory [--check]" >&2
    exit 2
fi
if [[ "$(uname -s)" != Darwin || "$(uname -m)" != arm64 ]]; then
    echo "Run on Apple Silicon using a native arm64 shell." >&2
    exit 1
fi

check="${2:-}"
if [[ -z "$check" ]]; then
    for tool in uv swiftc clang++ make curl shasum; do
        command -v "$tool" >/dev/null || { echo "Missing $tool" >&2; exit 1; }
    done
    mkdir -p "$1/runtime" "$1/weights" "$1/video"
fi
d="$(cd "$1" && pwd -P)"
cd "$(dirname "$0")/.."
export COPYFILE_DISABLE=1 UV_CACHE_DIR="${UV_CACHE_DIR:-$d/cache}" PYTHONDONTWRITEBYTECODE=1

digest_matches() {
    [[ -f "$1" ]] && [[ "$(shasum -a 256 < "$1" | awk '{print $1}')" == "$2" ]]
}

# A partial GitHub release download can be resumed after an interruption.
# Never unpack, load, or publish a file before its digest matches.
fetch_verified() {
    local file="$d/$1" sha="$2" url="$3" partial="$d/$1.part"
    if digest_matches "$file" "$sha"; then
        echo "Verified $1"
        return
    fi
    if [[ -n "$check" ]]; then
        echo "Missing file or invalid SHA256: $1" >&2
        exit 1
    fi
    echo "Downloading $1"
    local curl_args=(-fsSL --proto '=https' --proto-redir '=https' --connect-timeout 30 --retry 3)
    local attempt code
    for attempt in 1 2 3 4; do
        if digest_matches "$partial" "$sha"; then break; fi
        code=0
        curl "${curl_args[@]}" -C - -o "$partial" "$url" || code=$?
        # A truncated response needs a new range request from the saved offset.
        if [[ "$code" == 18 || "$code" == 28 || "$code" == 56 ]]; then continue; fi
        if ! digest_matches "$partial" "$sha"; then
            # Servers without range support and stale partial files need a fresh transfer.
            curl "${curl_args[@]}" -o "$partial" "$url"
        fi
        break
    done
    if ! digest_matches "$partial" "$sha"; then
        echo "SHA256 mismatch: $1" >&2
        exit 1
    fi
    mv "$partial" "$file"
}

realesrgan=https://github.com/xinntao/Real-ESRGAN/releases/download
kair=https://github.com/cszn/KAIR/releases/download/v1.0
fetch_verified weights/RealESRGAN_x4plus_anime_6B.pth \
    f872d837d3c90ed2e05227bed711af5671a6fd1c9f7d7e91c911a61f155e99da \
    "$realesrgan/v0.2.2.4/RealESRGAN_x4plus_anime_6B.pth"
fetch_verified weights/RealESRGAN_x4plus.pth \
    4fa0d38905f75ac06eb49a7951b426670021be3018265fd191d2125df9d682f1 \
    "$realesrgan/v0.1.0/RealESRGAN_x4plus.pth"
fetch_verified weights/RealESRGAN_x2plus.pth \
    49fafd45f8fd7aa8d31ab2a22d14d91b536c34494a5cfe31eb5d89c2fa266abb \
    "$realesrgan/v0.2.1/RealESRGAN_x2plus.pth"
fetch_verified weights/realesr-general-x4v3.pth \
    8dc7edb9ac80ccdc30c3a5dca6616509367f05fbc184ad95b731f05bece96292 \
    "$realesrgan/v0.2.5.0/realesr-general-x4v3.pth"
fetch_verified weights/realesr-animevideov3.pth \
    b8a8376811077954d82ca3fcf476f1ac3da3e8a68a4f4d71363008000a18b75d \
    "$realesrgan/v0.2.5.0/realesr-animevideov3.pth"
fetch_verified weights/drunet_color.pth \
    479abe3c5327dfd10ff54a80ec7d4098ca80752a5c9492cdff31cee430bec4b4 \
    "$kair/drunet_color.pth"
fetch_verified weights/scunet_color_real_psnr.pth \
    fa78899ba2caec9d235a900e91d96c689da71c42029230c2028b00f09f809c2e \
    "$kair/scunet_color_real_psnr.pth"
# CodeFormer is subject to S-Lab License 1.0 (non-commercial use).
fetch_verified runtime/CodeFormer.txt \
    cfd654022bdc44fdd809670d50239bcb1ebf2f4a661dca7e328f93c269538246 \
    https://raw.githubusercontent.com/sczhou/CodeFormer/master/LICENSE
fetch_verified weights/codeformer.onnx \
    91e7e881c5001fea4a535e8f96eaeaa672d30c963a678a3e27f0429a6620f57a \
    https://huggingface.co/bluefoxcreation/Codeformer-ONNX/resolve/9cc4651c963e9366ecbed61b89e73d4bb2816eb1/codeformer.onnx
fetch_verified runtime/onnxruntime-osx-arm64-1.22.0.tgz \
    cab6dcbd77e7ec775390e7b73a8939d45fec3379b017c7cb74f5b204c1a1cc07 \
    https://github.com/microsoft/onnxruntime/releases/download/v1.22.0/onnxruntime-osx-arm64-1.22.0.tgz
fetch_verified runtime/libwebp-1.6.0.tar.gz \
    e4ab7009bf0629fd11982d4c2aa83964cf244cffba7347ecd39019a9e38c4564 \
    https://storage.googleapis.com/downloads.webmproject.org/releases/webp/libwebp-1.6.0.tar.gz
fetch_verified runtime/Real-ESRGAN.txt \
    4a699ec4863d96a91fc265948a0c90033f7e8735d515524dcf3444736406e0c2 \
    https://raw.githubusercontent.com/xinntao/Real-ESRGAN/master/LICENSE
fetch_verified runtime/KAIR.txt \
    448e69b705d64f21bf8cb86562301e0edd99ac79026064ddd75af8242b067be5 \
    https://raw.githubusercontent.com/cszn/KAIR/master/LICENSE
fetch_verified runtime/SCUNet.txt \
    db7c4e3148d7ff287423d0d62716c6519c71cbcabeb0369cf24c4e14a33865cb \
    https://raw.githubusercontent.com/cszn/SCUNet/main/LICENSE
fetch_verified runtime/GPL-3.0.txt \
    8ceb4b9ee5adedde47b31e975c1d90c73ad27b6b165a1dcd80c7c545eb65b903 \
    https://raw.githubusercontent.com/qt/qtbase/v6.8.3/LICENSES/GPL-3.0-only.txt
fetch_verified runtime/LGPL-3.0.txt \
    da7eabb7bafdf7d3ae5e9f223aa5bdc1eece45ac569dc21b3b037520b4464768 \
    https://raw.githubusercontent.com/qt/qtbase/v6.8.3/LICENSES/LGPL-3.0-only.txt
fetch_verified runtime/rife-ncnn-vulkan-20221029-macos.zip \
    4a63a1f3c9c715773c57d2ee51df1b315ed20cd6c63103e45c483ecc4400b595 \
    https://github.com/nihui/rife-ncnn-vulkan/releases/download/20221029/rife-ncnn-vulkan-20221029-macos.zip
fetch_verified runtime/realcugan-ncnn-vulkan-20220728-macos.zip \
    0df908cbb98b480f85897221b96d37b0bdb70f82d81b2c7037fe950dd5c0fa33 \
    https://github.com/nihui/realcugan-ncnn-vulkan/releases/download/20220728/realcugan-ncnn-vulkan-20220728-macos.zip
fetch_verified runtime/realesrgan-ncnn-vulkan-20220424-macos.zip \
    e0ad05580abfeb25f8d8fb55aaf7bedf552c375b5b4d9bd3c8d59764d2cc333a \
    "$realesrgan/v0.2.5.0/realesrgan-ncnn-vulkan-20220424-macos.zip"
fetch_verified runtime/ffmpeg-8.0.1.tar.xz \
    05ee0b03119b45c0bdb4df654b96802e909e0a752f72e4fe3794f487229e5a41 \
    https://ffmpeg.org/releases/ffmpeg-8.0.1.tar.xz
fetch_verified runtime/x264-31e19f92.tar.bz2 \
    01a4acb74eea1118c3aa96c3e18ee3384bc1f2bc670f31fb0f63be853e4d9d08 \
    https://code.videolan.org/videolan/x264/-/archive/31e19f92f00c7003fa115047ce50978bc98c3a0d/x264-31e19f92f00c7003fa115047ce50978bc98c3a0d.tar.bz2
fetch_verified runtime/x265_3.6.tar.gz \
    663531f341c5389f460d730e62e10a4fcca3428ca2ca109693867bc5fe2e2807 \
    https://bitbucket.org/multicoreware/x265_git/downloads/x265_3.6.tar.gz
if [[ -n "$check" ]]; then exit 0; fi

if [[ ! -x "$d/ui/bin/python" ]]; then uv venv --python 3.12 "$d/ui"; fi
uv pip install --python "$d/ui/bin/python" \
    PySide6-Essentials==6.8.3 PySide6-Addons==6.8.3 shiboken6==6.8.3 \
    numpy==1.26.4 pyinstaller==6.22.3 pyinstaller-hooks-contrib==2026.11 \
    pillow==12.1.1 pillow-heif==1.2.1

python="$d/venv/bin/python"
if [[ ! -x "$python" ]]; then
    uv venv --python 3.12 "$d/venv"
fi
"$python" -c 'import platform,sys; assert sys.version_info[:2] == (3,12) and platform.machine() == "arm64", "Expected arm64 Python 3.12"'
uv pip install --python "$python" \
    torch==2.7.0 coremltools==9.0 numpy==1.26.4 einops==0.8.2 pillow==13.0.0 \
    dmgbuild==1.6.5 ds-store==1.3.4 mac-alias==2.2.4 cmake \
    attrs==26.1.0 cattrs==26.2.1 filelock==4.7.0 fsspec==2026.9.0 \
    jinja2==3.1.6 markupsafe==3.0.4 mpmath==1.3.0 networkx==3.7 \
    packaging==26.4 protobuf==7.37.1 pyaml==26.7.0 pyyaml==6.0.5 \
    setuptools==84.2.1 sympy==1.14.0 tqdm==4.70.2 typing-extensions==4.16.0

if [[ ! -f "$d/runtime/libwebp-1.6.0/src/.libs/libwebp.a" ]]; then
    (
        cd "$d/runtime"
        rm -rf onnxruntime-osx-arm64-1.22.0 libwebp-1.6.0
        tar -xzf onnxruntime-osx-arm64-1.22.0.tgz
        tar -xzf libwebp-1.6.0.tar.gz
        cd libwebp-1.6.0
        ./configure --disable-shared --enable-static --enable-libwebpmux --disable-libwebpdemux \
            --disable-gl --disable-sdl --disable-png --disable-jpeg --disable-tiff --disable-gif \
            CFLAGS='-O3 -mmacosx-version-min=13.3'
        make -j4
    )
fi

# Extract native arm64 slices and weights for the video engines.
(
    vtmp="$d/video-unpack"
    rm -rf "$vtmp" "$d/video"
    mkdir -p "$vtmp" "$d/video/bin" "$d/video/models/rife" "$d/video/models/realcugan" "$d/video/models/realesrgan/models"
    unzip -q "$d/runtime/rife-ncnn-vulkan-20221029-macos.zip" -d "$vtmp/rife"
    unzip -q "$d/runtime/realcugan-ncnn-vulkan-20220728-macos.zip" -d "$vtmp/cugan"
    unzip -q "$d/runtime/realesrgan-ncnn-vulkan-20220424-macos.zip" -d "$vtmp/esr"
    rife_root="$vtmp/rife/rife-ncnn-vulkan-20221029-macos"
    cugan_root="$vtmp/cugan/realcugan-ncnn-vulkan-20220728-macos"
    esr_root="$vtmp/esr"
    lipo -thin arm64 "$rife_root/rife-ncnn-vulkan" -output "$d/video/bin/rife-ncnn-vulkan"
    lipo -thin arm64 "$cugan_root/realcugan-ncnn-vulkan" -output "$d/video/bin/realcugan-ncnn-vulkan"
    lipo -thin arm64 "$esr_root/realesrgan-ncnn-vulkan" -output "$d/video/bin/realesrgan-ncnn-vulkan"
    chmod 755 "$d/video/bin/"*
    cp -R "$rife_root/rife-v4.6" "$d/video/models/rife/VERO Pro"
    cp -R "$rife_root/rife-anime" "$d/video/models/rife/VERO Plus"
    cp -R "$cugan_root/models-se" "$d/video/models/realcugan/models-se"
    cp "$esr_root/models/realesrgan-x4plus."* "$d/video/models/realesrgan/models/"
    cp "$esr_root/models/realesr-animevideov3-x"* "$d/video/models/realesrgan/models/"
    cp "$rife_root/LICENSE" "$d/runtime/RIFE-ncnn-vulkan.txt"
    cp "$cugan_root/LICENSE" "$d/runtime/Real-CUGAN-ncnn-vulkan.txt"
    cp runtime/video/windows/realesrgan/LICENSE "$d/runtime/Real-ESRGAN-ncnn-vulkan.txt"
    rm -rf "$vtmp"
)

bash macOS/Tools/ffmpeg.sh "$d"

swiftc -module-cache-path "$d/swift" -O macOS/Tools/Compile.swift -o "$d/compile"
# Isolate the converters to keep large intermediate tensors out of the next run.
for name in quick general animevideo light anime clean photo; do
    "$python" macOS/Tools/convert.py "$d" "$name"
    "$d/compile" "$d" "$name"
done
echo "Validated seven Core ML models in $d/models"
