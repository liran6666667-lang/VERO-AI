# Model files

Model weights are intentionally excluded from this repository because they
exceed GitHub's normal per-file limit and some have non-commercial license
terms.

Required files:

- `realesrgan-x4plus.onnx`
- `realesrgan-anime.onnx`
- `realesrgan-x2plus.onnx`
- `drunet-color.onnx`
- `scunet-real.onnx`
- `realesr-general-x4v3.onnx`
- `face_det_10g.onnx`
- `gfpgan.onnx`
- `codeformer.onnx`

Windows 视频功能还需要按其许可证准备 `runtime/video/windows/` 下的 RIFE、
Real-CUGAN、Real-ESRGAN ncnn 运行时及 FFmpeg；文件清单和来源见根目录
`MODELS.md`、`FFMPEG_SOURCE.md`。

See the root `MODELS.md` for sources, licenses, sizes and SHA256 checksums.
