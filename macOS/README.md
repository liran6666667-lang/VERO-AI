# VERO 1.0 for Mac

## 安装与使用

支持 Apple 芯片 Mac，部署目标为 macOS 13.3 或更高版本。实际验证机型为 16 GB Apple M4，系统为 macOS 15.7.3。

1. 打开 `dist/VERO-AI-1.0-Mac-Apple-Silicon.dmg`，把 VERO 拖到右侧的「应用程序」文件夹。若已安装旧版，先退出 VERO，再选择「替换」。
2. 从「应用程序」启动 VERO。此构建使用本地临时签名，未经 Apple Developer ID 签名或公证。若系统拦截，请先核对随附 SHA256，确认来源可信后再按系统提示操作。
3. 单击「打开一张图片」卡片或空白画布，或把图片拖入窗口。也可用 ⌘O。⌘, 打开设置。
4. 选择场景、模型、修复强度和输出倍率后单击「开始修复」。默认在原图旁写入带有 `_vero` 后缀的文件，同名会自动编号。通过「文件」菜单可在访达中显示结果。

保留原版 PySide6 主窗口、模型图标、明暗主题、对比拖杆、裁剪、旋转、镜像及四档能量条，
并增加「修图 / 补帧 / 超分 / 设置」四段导航。强度默认为普通 30%，另有原图 0%、
推荐 70% 和 Ultra 100%。0% 跳过模型，按选定倍率缩放。字体使用 macOS 的苹方，
标题栏、文件选择器和快捷键使用 Mac 系统行为。小屏幕上侧栏可滚动。

## 本地推理

- 内置 Real-ESRGAN x4plus、x2plus、动漫 6B、general x4v3、animevideov3、DRUNet 和 SCUNet 共七个原生 FP16 Core ML 模型，统一采用 `672×392` / `704×424`（有效块 `640×360`，1080P 恰好 `3×3 = 9` 块；SCUNet 保持 `192×192` 固定窗口）与 Apple `Accelerate` (`vImage`/`vDSP`) SIMD 像素管线。开启加速时通过闭环动态调度器自动在神经网络引擎（ANE）与 Metal GPU 之间按实测耗时自适应分配分块并持久化硬件标定（适配 M1–M4 基础/Pro/Max/Ultra 各规格芯片），无风扇机型进入高热状态时自动卸下 GPU 并发以防止降频；关闭加速则严格运行纯 CPU 模式。
- 低显存模式跳过双引擎副本加载并分行解码输入，降低内存峰值。每次任务结束都会释放独立推理进程。开启「显存优化」会将性能选项降一档。
- 在「选择 AI 模型」中选「VERO 人像修复 Pro」。安装包内置 [CodeFormer ONNX](https://huggingface.co/bluefoxcreation/Codeformer-ONNX/blob/9cc4651c963e9366ecbed61b89e73d4bb2816eb1/codeformer.onnx)，校验值与 [VERO 模型清单](../MODELS.md) 一致。直接从应用读取，无需联网或手动导入。使用和分发须遵守 [S-Lab License 1.0](https://github.com/sczhou/CodeFormer/blob/master/LICENSE)，仅限非商业用途，商用请联系原作者。许可全文随软件提供，见「文件 → 开源许可 → CodeFormer.txt」。
- 去压缩痕迹沿用原工程 DRUNet 的较强噪声参数。普通人像修复使用 Vision 五点定位与局部增强。两种人像模式均使用 Vision 检测，无需 SCRFD。若已有合法使用权，可通过「文件 → 导入人像模型」导入匹配校验值的 GFPGAN 文件，用于普通人像修复。安装包未附带 GFPGAN 或 SCRFD。
- 修图模块处理静态图片，多帧文件只处理第一帧。修复输出为 8 位通道，JPEG 透明区域铺白。
  保留受支持的照片拍摄信息，可能包含位置信息。处理过程不上传文件。
- 视频模块完整集成原生 `arm64` 运行时，并在 16 GB Apple M4（macOS 15.7.3）实机验证通过：
  - 补帧：内置 VERO Pro（RIFE v4.6）与 VERO Plus（RIFE Anime 1.8）原生 `arm64` MoltenVK/Metal GPU 引擎，按 Apple Silicon 核心数与统一内存自动扩展 `-j` 并发线程、支持多核转场与重复帧检测及 CPU 自动回退。
  - 超分：VERO 3D（真实 23 层 `Real-ESRGAN x4plus` 权重）、VERO 通用增强（`Real-ESRGAN General x4v3`）与 VERO 轻量（`AnimeVideo-v3`）全部采用「`FFmpeg VideoToolbox` 硬件解码 → `VEROEngine --video-stream` 常驻 Core ML（ANE / ANE+GPU 闭环负载均衡）+ `Accelerate vImage` 统一内存直接缩放到目标分辨率与强度混合 → `FFmpeg VideoToolbox` 硬件编码」零磁盘 PNG 流水线（1080P 转 4K 不再生成 8K 中间图，零 PNG 读写）；关闭加速时走真实 Core ML 纯 CPU 模式，不再触发原版 `realesrgan-ncnn-vulkan -g -1` 报错。VERO 2D（`Real-CUGAN models-se` 含降噪档位）采用自适应分块与并发线程、零重压缩硬链接与多核 NEON 后处理加速。
  - 编解码：内置从官方源码编译的原生 `arm64` `ffmpeg` 与 `ffprobe`（FFmpeg 8.0.1），开启 GPU 加速时预览、成片与导出均优先调用 Apple 媒体引擎硬件编解码（`VideoToolbox`：`h264_videotoolbox` / `hevc_videotoolbox`），不可用或关闭 GPU 时明确使用 `libx264` / `libx265`。

## 本地构建

在 Apple Silicon 原生终端中，从项目根目录运行。需安装 Apple 命令行开发工具和 uv。构建阶段需要网络下载依赖和公开模型，安装包本身可以离线运行。请在本地 APFS 卷上准备临时目录，以保留 macOS 应用包的符号链接和签名。

```bash
d="$(mktemp -d /private/tmp/vero-build.XXXXXX)"
bash macOS/prepare.sh "$d"
bash macOS/build.sh "$d"
bash macOS/package.sh "$d"
```

`prepare.sh` 对七份上游权重和两个运行库归档进行 SHA256 校验。转换后用 PyTorch 参考张量和真实 Core ML 推理比对。模型仅放在构建目录和应用包内。构建不会上传或发布任何文件。Mac 版使用 `macOS/run.py` 启动原始 `app/ui.py`，经 `app/mac_runtime.py` 调用随包的 `VEROEngine`。

## 验证

```bash
bash macOS/prepare.sh "$d" --check
"$d/ui/bin/python" macOS/Tests/OriginalUI.py "$d/shots"
bash macOS/build.sh "$d" test
"$d/test/VERO.app/Contents/MacOS/VERO" "$d"
"$d/release/VERO.app/Contents/MacOS/VERO" --selftest
if test -f "$d/astronaut.png"; then
    "$d/ui/bin/python" macOS/Tests/PortraitPro.py "$d/release/VERO.app" "$d/astronaut.png" "$d/pro-test"
fi
VERO_HELPER="$d/release/VERO.app/Contents/MacOS/VEROEngine" "$d/ui/bin/python" tests/test_video_core.py
VERO_HELPER="$d/release/VERO.app/Contents/MacOS/VEROEngine" QT_QPA_PLATFORM=offscreen "$d/ui/bin/python" tests/smoke_video_ui.py
codesign --verify --deep --strict "$d/release/VERO.app"
(cd dist && shasum -a 256 -c VERO-AI-1.0-Mac-Apple-Silicon.dmg.sha256)
```

界面回归测试校验原版 ParticleSlider 类的源码摘要、四档手势、粒子动画和两处单击选图。引擎测试覆盖分块、低内存模式、透明度、EXIF 方向、同名保护、取消和导出。人像端到端测试在构建目录存在 [scikit-image 的公开 astronaut 样图](https://scikit-image.org/docs/stable/api/skimage.data.html#skimage.data.astronaut) 时运行。第三方许可位于 VERO.app 的 Contents/Resources/Licenses 中。
