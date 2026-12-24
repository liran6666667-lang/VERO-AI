#!/bin/bash
# Run from the project checkout on an Apple Silicon Mac.
set -euo pipefail
cd "$(dirname "$0")/.."
d="$(cd "$1" && pwd)"
kind="${2:-release}"
export COPYFILE_DISABLE=1
(
    cd "$d"
    printf '%s  %s\n' \
        91e7e881c5001fea4a535e8f96eaeaa672d30c963a678a3e27f0429a6620f57a weights/codeformer.onnx \
        cfd654022bdc44fdd809670d50239bcb1ebf2f4a661dca7e328f93c269538246 runtime/CodeFormer.txt | shasum -a 256 -c -
)
ort="$d/runtime/onnxruntime-osx-arm64-1.22.0"
webp="$d/runtime/libwebp-1.6.0"
target=arm64-apple-macos13.3
src=macOS/Sources
app="$d/$kind/VERO.app"
root="$app/Contents"
res="$root/Resources"
if [[ ! -f "$d/VERO.icns" ]]; then
    swiftc -module-cache-path "$d/swift" macOS/Tools/Icon.swift -o "$d/icon"
    "$d/icon" "$d/VERO.iconset"
    iconutil -c icns "$d/VERO.iconset" -o "$d/VERO.icns"
fi
if [[ "$kind" == release && "${VERO_REUSE_UI:-0}" != 1 ]]; then
    VERO_STAGE="$d" PYINSTALLER_CONFIG_DIR="$d/pycache" "$d/ui/bin/pyinstaller" \
      --noconfirm --distpath "$d/release" --workpath "$d/pack" macOS/VERO.spec
fi
mkdir -p "$root/MacOS" "$root/Frameworks" "$res/Licenses" "$res/Models/video"
cp "$d/VERO.icns" "$res"
cp "$d/weights/codeformer.onnx" "$res/Models/"
cp "$d/runtime/CodeFormer.txt" "$res/Licenses/"
for model in anime animevideo general quick clean light photo; do
    rm -rf "$res/Models/$model.mlmodelc"
    cp -R "$d/models/$model.mlmodelc" "$res/Models/"
done
rm -rf "$res/Models/video"
cp -R "$d/video/models" "$res/Models/video"
for tool in ffmpeg ffprobe; do
    cp "$d/ffmpeg-bin/$tool" "$root/MacOS/$tool"
    chmod 755 "$root/MacOS/$tool"
done
for engine in rife-ncnn-vulkan realcugan-ncnn-vulkan realesrgan-ncnn-vulkan; do
    cp "$d/video/bin/$engine" "$root/MacOS/$engine"
    chmod 755 "$root/MacOS/$engine"
done
cp LICENSE "$res/Licenses/VERO.txt"
cp "$ort/LICENSE" "$res/Licenses/ONNXRuntime.txt"
cp "$ort/ThirdPartyNotices.txt" "$res/Licenses/ONNXNotices.txt"
cp "$webp/COPYING" "$res/Licenses/WebP.txt"
cp "$webp/PATENTS" "$res/Licenses/WebP-Patents.txt"
cp "$d/runtime/"{Real-ESRGAN,KAIR,SCUNet}.txt "$res/Licenses/"
cp "$d/runtime/"{RIFE-ncnn-vulkan,Real-CUGAN-ncnn-vulkan,Real-ESRGAN-ncnn-vulkan}.txt "$res/Licenses/"
cp "$d/runtime/"{FFmpeg-GPLv3,x264,x265}.txt "$res/Licenses/"
cp macOS/NOTICE.txt "$res/Licenses/"
cp "$d/runtime/GPL-3.0.txt" "$d/runtime/LGPL-3.0.txt" "$res/Licenses/"
lib="$d/ui/lib/python3.12/site-packages"
cp "$lib"/pillow-*.dist-info/licenses/LICENSE "$res/Licenses/Pillow.txt"
cp "$lib"/pillow_heif-*.dist-info/licenses/LICENSE.txt "$res/Licenses/Pillow-HEIF.txt"
cp "$lib"/pillow_heif-*.dist-info/licenses/LICENSES_bundled.txt "$res/Licenses/HEIF-dependencies.txt"
cp "$lib"/pyinstaller-*.dist-info/licenses/COPYING.txt "$res/Licenses/PyInstaller.txt"
for np_lic in "$lib"/numpy-*.dist-info/LICENSE.txt "$lib"/numpy-*.dist-info/licenses/LICENSE.txt; do
    if [[ -f "$np_lic" ]]; then cp "$np_lic" "$res/Licenses/NumPy.txt"; break; fi
done
cp "$("$d/ui/bin/python" -c 'import sys;print(sys.base_prefix)')/lib/python3.12/LICENSE.txt" "$res/Licenses/Python.txt"
cp macOS/Info.plist "$root"
cp "$ort/lib/libonnxruntime.1.22.0.dylib" "$root/Frameworks/"
clang++ -std=c++17 -O3 -target "$target" -I"$ort/include" -I"$webp/src" -c "$src/Bridge.cpp" -o "$d/bridge.o"
if [[ "$kind" = test ]]; then
    set -- macOS/Tests/Regression.swift
    name=VERO
    /usr/libexec/PlistBuddy -c 'Set :CFBundleIdentifier com.liran6666667.vero.tests' "$root/Info.plist"
else
    set -- macOS/Sources/Helper.swift
    name=VEROEngine
fi
swiftc -target "$target" -module-cache-path "$d/swift" -O -whole-module-optimization \
   -import-objc-header "$src/Bridge.h" "$src/"{Images,Engine,Portrait}.swift "$@" "$d/bridge.o" \
   "$webp/src/mux/.libs/libwebpmux.a" "$webp/src/.libs/libwebp.a" "$webp/sharpyuv/.libs/libsharpyuv.a" \
   -framework Accelerate -framework Metal \
   -L"$ort/lib" -lonnxruntime -lc++ -Xlinker -rpath -Xlinker @executable_path/../Frameworks \
   -o "$root/MacOS/$name"
for bin_file in "$root/MacOS/$name" "$root/MacOS/ffmpeg" "$root/MacOS/ffprobe" \
    "$root/MacOS/rife-ncnn-vulkan" "$root/MacOS/realcugan-ncnn-vulkan" "$root/MacOS/realesrgan-ncnn-vulkan"; do
    codesign --force --sign - "$bin_file"
done
codesign --force --sign - "$root/Frameworks/libonnxruntime.1.22.0.dylib"
codesign --force --sign - "$app"
codesign --verify --strict --deep --verbose=1 "$app"
file "$root/MacOS/"*
du -sh "$app"
