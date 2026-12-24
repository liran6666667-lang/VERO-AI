# VERO AI 1.0

VERO AI 是一款本地 AI 图片修复与视频画质增强软件。图片、视频、模型权重和任务结果
都在本机处理，不调用云端 API，不上传素材。  

开发者：吟年   版本：1.0

## 功能

- 修图：保留 Real-ESRGAN、DRUNet、SCUNet、GFPGAN、CodeFormer，以及裁剪、旋转、
  镜像、前后对比和输出格式设置。显存优化只作用于静态图片。
- 补帧：VERO Pro 与 VERO Plus，支持 2×、4×、30/60/90/120 FPS、转场保护和
  重复帧保护。音轨、时长与原分辨率随成片保留。
- 超分：Real-ESRGAN x4plus、General x4v3、AnimeVideo-v3 与 Real-CUGAN，支持
  原分辨率画质增强、2×、4×、1080P、2K、4K 和保持宽高比的自定义尺寸。
- 视频预览：按当前时间轴生成连续 2 秒真实 AI 预览；支持播放、时间轴、前后切换。
  超分使用同步分割线展示同一时间点、同一区域的原视频与修复结果。
- 结果传递：完整补帧结果可进入超分，完整超分结果也可进入补帧。2 秒预览、失败和
  取消任务不会进入下一板块。
- 批量视频：一次选择多个视频后按同一模块参数顺序处理；每个成片使用不覆盖的独立
  文件名导出，最后一项继续作为完整结果向下一板块传递。
- 缓存：设置页显示可清理缓存的真实占用，清理时跳过活动任务、完整结果和正式导出。

## 视频模型

Windows 发行包随附官方 ncnn Vulkan 运行时、模型、FFmpeg 和 ffprobe：

| 类型 | VERO 中显示的名称 | 上游版本 | 本地后端 |
| --- | --- | --- | --- |
| 补帧 | VERO Pro | RIFE v4.6 / ncnn 20221029 | Vulkan GPU，CPU 回退 |
| 补帧 | VERO Plus | RIFE Anime 1.8 / ncnn 20221029 | Vulkan GPU，CPU 回退 |
| 超分 | VERO 3D | Real-ESRGAN x4plus / ncnn v0.2.0 | Vulkan GPU，CPU 回退 |
| 超分 | VERO 通用增强 | Real-ESRGAN General x4v3 权重转 ONNX | DirectML、CPU |
| 超分 | VERO 轻量 | Real-ESRGAN AnimeVideo-v3 / ncnn v0.2.0 | Vulkan GPU，CPU 回退 |
| 超分 | VERO 2D | Real-CUGAN models-se / ncnn 20220728 | Vulkan GPU，CPU 回退 |

降噪强度只在支持降噪的 VERO 2D 模型下显示；其他模型不会留下灰色不可用控件。

Practical-RIFE 4.26 的官方权重目前只发布在 Google Drive 和百度网盘，没有可验证的
官方 Windows ncnn 发行包；本项目没有把它改名伪装为可用模型。已实测稳定的
VERO Pro（底层 RIFE v4.6）作为 Windows 默认补帧模型。来源、版本、许可证和校验值见
[MODELS.md](MODELS.md) 与 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

## 快速开始

要求 Windows 10/11 x64。发行安装包无需用户预装 Python 或 FFmpeg。


视频模块首次处理时按当前硬件选择 Vulkan 或 DirectML。若所选 GPU 引擎不可用，程序
会回退到 CPU，并在处理结果或导出信息中明确报告实际后端，不把 CPU 推理标成 GPU。


## macOS

支持 Apple Silicon（M 系列芯片，macOS 13.3 及以上），已在 16 GB Apple M4（macOS 15.7.3）
实机完成全功能验证：修图（6 个 Core ML 模型 + Vision 人像增强 + 内置 CodeFormer ONNX）、
补帧（VERO Pro / VERO Plus 原生 arm64 MoltenVK/Metal GPU 与 CPU 回退）、超分（VERO 3D /
VERO 通用增强 Core ML 批量帧推理 / VERO 轻量 / VERO 2D 降噪）以及原生 arm64 FFmpeg/ffprobe
（含 Apple `h264_videotoolbox` / `hevc_videotoolbox` 硬件编码与 `libx264` / `libx265`
回退）。构建与验证说明见 [macOS/README.md](macOS/README.md)。

## 许可证

VERO 源代码使用 MIT License，见 [LICENSE](LICENSE)。第三方程序、模型权重与 FFmpeg
不自动继承该许可证，详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
