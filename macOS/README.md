# VERO 1.0 for Mac

## 安装与使用

支持 Apple 芯片 Mac，部署目标为 macOS 13.3 或更高版本。实际验证机型为 16 GB Apple M4，系统为 macOS 15.7.3。

1. 打开 `dist/VERO-1.0-Mac-Apple-Silicon.dmg`，把 VERO 拖到右侧的「应用程序」文件夹。若已安装旧版，先退出 VERO，再选择「替换」。
2. 从「应用程序」启动 VERO。此构建使用本地临时签名，未经 Apple Developer ID 签名或公证。若系统拦截，请先核对随附 SHA256，确认来源可信后再按系统提示操作。
3. 单击「打开一张图片」卡片或空白画布，或把图片拖入窗口。也可用 ⌘O。⌘, 打开设置。
4. 选择场景、模型、修复强度和输出倍率后单击「开始修复」。默认在原图旁写入带有 `_vero` 后缀的文件，同名会自动编号。通过「文件」菜单可在访达中显示结果。

保留原版 PySide6 主窗口、模型图标、明暗主题、对比拖杆、裁剪、旋转、镜像及四档能量条，
并增加「修图 / 补帧 / 超分 / 设置」四段导航。强度默认为普通 30%，另有原图 0%、
推荐 70% 和 Ultra 100%。0% 跳过模型，按选定倍率缩放。字体使用 macOS 的苹方，
标题栏、文件选择器和快捷键使用 Mac 系统行为。小屏幕上侧栏可滚动。

## 本地推理

- 内置 Real-ESRGAN x4plus、x2plus、动漫 6B、general x4v3、DRUNet 和 SCUNet 共六个 Core ML 模型。CPU、GPU 与神经网络引擎的实际调度由 Core ML 决定。关闭加速则使用 CPU。
- 低显存模式分行解码输入，降低内存峰值。每次任务结束都会释放独立推理进程。开启「显存优化」会将性能选项降一档。
- 在「选择 AI 模型」中选「VERO 人像修复 Pro」。安装包内置 [CodeFormer ONNX](https://huggingface.co/bluefoxcreation/Codeformer-ONNX/blob/9cc4651c963e9366ecbed61b89e73d4bb2816eb1/codeformer.onnx)，校验值与 [VERO 模型清单](../MODELS.md) 一致。直接从应用读取，无需联网或手动导入。使用和分发须遵守 [S-Lab License 1.0](https://github.com/sczhou/CodeFormer/blob/master/LICENSE)，仅限非商业用途，商用请联系原作者。许可全文随软件提供，见「文件 → 开源许可 → CodeFormer.txt」。
- 去压缩痕迹沿用原工程 DRUNet 的较强噪声参数。普通人像修复使用 Vision 五点定位与局部增强。两种人像模式均使用 Vision 检测，无需 SCRFD。若已有合法使用权，可通过「文件 → 导入人像模型」导入匹配校验值的 GFPGAN 文件，用于普通人像修复。安装包未附带 GFPGAN 或 SCRFD。
- 修图模块处理静态图片，多帧文件只处理第一帧。修复输出为 8 位通道，JPEG 透明区域铺白。
  保留受支持的照片拍摄信息，可能包含位置信息。处理过程不上传文件。
- 视频超分中的 Real-ESRGAN General x4v3 复用现有 Core ML `VEROEngine`，按帧读取并
  保持原帧率。补帧与 Real-CUGAN 所需的 MoltenVK 运行时当前没有在 Apple Silicon
  实机验证，因此本仓库不把它们冒充为 Mac 已验证功能。Windows 发行包已集成并实测
  RIFE、Real-CUGAN 与 Real-ESRGAN 的 Vulkan/CPU 路径。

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
codesign --verify --deep --strict "$d/release/VERO.app"
(cd dist && shasum -a 256 -c VERO-1.0-Mac-Apple-Silicon.dmg.sha256)
```

界面回归测试校验原版 ParticleSlider 类的源码摘要、四档手势、粒子动画和两处单击选图。引擎测试覆盖分块、低内存模式、透明度、EXIF 方向、同名保护、取消和导出。人像端到端测试在构建目录存在 [scikit-image 的公开 astronaut 样图](https://scikit-image.org/docs/stable/api/skimage.data.html#skimage.data.astronaut) 时运行。第三方许可位于 VERO.app 的 Contents/Resources/Licenses 中。
