# VERO 1.0 video verification report

## Test environment

- Host: Windows x64
- GPU: AMD Radeon RX 580 2048SP
- Vulkan: 1.3.260
- ONNX Runtime DirectML: 1.24.4
- PyTorch: 2.15.0 CPU
- FFmpeg / ffprobe: 9.0.1
- Python: 3.12

The AMD GPU lines below are real executions with `-g 0` for ncnn Vulkan or
`DmlExecutionProvider` for ONNX Runtime. The unverified systems are listed
separately and are never counted as hardware passes.

## Automated real-inference checks

`tests/test_video_core.py` passed on the host above:

- VERO Pro (RIFE v4.6): original frames were interpolated to a larger frame count; output
  frames differed from the source frames, and the reported target FPS matched
  the requested factor.
- RIFE 2-second preview: generated from a moving 64×48 test video. The preview
  was written only under `video-cache/previews`, retained a stereo/mono source
  audio track as AAC, and produced approximately two seconds at twice the source
  frame count.
- VERO 2D (underlying Real-CUGAN): three source frames produced three real upscaled frames at 2×
  resolution.
- VERO 通用增强 (underlying Real-ESRGAN General x4v3): official checkpoint converted to ONNX, checked
  numerically against the PyTorch reference (mean absolute difference below
  `2e-7`), then run through DirectML for video frames. Output differed from a
  plain resize and returned to the requested original resolution.
- Full RIFE task: a real short video with AAC audio was processed through
  extract → RIFE → encode → probe; audio remained present, resolution remained
  unchanged, and the frame count increased.
- Sequential batch: two short real H.264/AAC inputs were processed through the
  same RIFE core, exported to unique non-overwriting files, and only the final
  complete managed result remained available for module handoff.
- Export: the managed complete result was encoded to a separate MP4 with the
  selected H.264 path and probed successfully.
- Cache/session: active cache leases were preserved, disposable staging was
  released, complete results were excluded from disposable cache statistics,
  and only a completed module result became the other module's input.

Earlier manual checks in the same workspace additionally ran the official
`onepiece_demo.mp4` (2D anime, 640×480, 23.98 FPS):

- VERO Pro 2-second preview: 96 output frames, 47.96 FPS, 640×480, AAC audio,
  about 2.00 s, backend reported as Vulkan GPU.
- VERO 2D 2-second preview: 48 output frames, 1280×960, 23.98 FPS, AAC audio,
  about 2.00 s, backend reported as Vulkan GPU.
- VERO 通用增强 2-second preview: 48 source/output frames at the
  requested original 640×480 resolution, AAC audio, about 2.00 s, backend
  reported as DirectML GPU.

## Three scene classes: measured results

The three scene classes are treated separately:

The external clips below were used only as local test inputs and are not copied
into the repository or installer:

- 2D anime: official Real-ESRGAN sample, downscaled to 320×240 for the common
  3-frame super-resolution pass.
- Real footage: Xiph/DERF `foreman` standard sequence, converted to a 176×144
  H.264/AAC test clip.
- 3D animation: Blender Open Movie `Sintel` trailer, downscaled to 320×180.

| Scene | Operation/model | Result | Backend |
| --- | --- | --- | --- |
| Real | VERO Pro, 2-second preview | 120 frames, 59.940 FPS, 176×144, 2.002 s, AAC, 59 AI frames | Vulkan GPU |
| Real | General x4v3, 3 frames, original-size enhancement | 3 frames, 176×144; mean absolute change 5.876/255 | DirectML GPU |
| 3D | VERO Pro, 2-second preview | 96 frames, 48.000 FPS, 320×180, 2.000 s, AAC, 46 AI + 1 protected frame | Vulkan GPU |
| 3D | General x4v3, 3 frames, original-size enhancement | 3 frames, 320×180; mean absolute change 2.229/255, max 7/255 | DirectML GPU |
| 2D anime | VERO Pro, 2-second preview | 96 frames, 47.960 FPS, 320×240, 2.002 s, AAC, 36 AI + 11 protected frames | Vulkan GPU |
| 2D anime | General x4v3, 3 frames, original-size enhancement | 3 frames, 320×240; mean absolute change 5.436/255 | DirectML GPU |

Additional model pass on the 640×480 anime sample:

- VERO Plus (RIFE Anime): 3 source frames → 6 frames at 48 FPS, Vulkan GPU.
- VERO 3D (underlying Real-ESRGAN x4plus) and VERO 轻量 (underlying AnimeVideo-v3): 3 frames each, real model inference,
  640×480 requested output, Vulkan GPU.
- VERO 2D: 48 frames at 1280×960, 23.98 FPS, AAC, Vulkan GPU.
- AMD hardware export: a complete 7.549 s H.264/AAC result was exported through
  `h264_amf` at 4 Mbps; FFmpeg reported 23.98 FPS and retained AAC audio.

A synthetic moving test pattern is used in the committed automated tests so the
repository remains distributable without carrying third-party footage.

## Apple Silicon (macOS arm64) verification

- Host: Apple M4 (10-core CPU / 10-core GPU / 16-core Neural Engine, 16 GB unified memory, fanless MacBook Air)
- OS: macOS 15.7.3 (`arm64`, deployment target `13.3`, `sysctl.proc_translated = 0`, 111/111 bundled Mach-O binaries verified native `arm64`)
- Image & Core ML video backend: Core ML (`MLProgram` FP16, `MLComputePlan` verified `1026/1026` ops on ANE / GPU with `0` CPU fallback) + `Accelerate` (`vImage`/`vDSP`) + closed-loop ANE/GPU tile balancer + ONNX Runtime 1.22.0 (`arm64`, CodeFormer)
- Video ncnn backend: native `arm64` MoltenVK / Metal (`[0 Apple M4]`, FP16/INT8, adaptive M-chip threads & tiling for RIFE and Real-CUGAN)
- Media tools: native `arm64` FFmpeg / ffprobe 8.0.1 (`VideoToolbox` HW decode/encode `h264_videotoolbox` / `hevc_videotoolbox`, `libx264`, `libx265`)

Measured passes on Apple M4:

- `VERO.app --selftest`, 40 Swift `EngineRegression` checks (all 7 Core ML models including `animevideo`), `OriginalUI.py` (including original `ParticleSlider` SHA-256), `test_theme_ui.py` (`0.02 ms` click / `11.22 ms` theme apply), `LaunchCheck.swift`, and `PortraitPro.py` (`CodeFormer` end-to-end face restoration) all passed.
- `tests/test_video_core.py` (all 18 real-inference suites including macOS zero-PNG streaming, honest CPU mode, and mid-stream cancellation) and `tests/smoke_video_ui.py` (`25.9 ms` timeline scrub latency) passed on the packaged `arm64` engines.
- Confirmed upstream `realesrgan-ncnn-vulkan -g -1` exits with code `255` (`invalid gpu device`, `0` frames), while `realcugan-ncnn-vulkan -g -1` and `rife-ncnn-vulkan -g -1` succeed. macOS `VERO 3D / 通用增强 / 轻量` now route to Core ML (`VEROEngine`) with true `.cpuOnly` execution when GPU is disabled, and the non-CoreML fallback path explicitly blocks broken `-g -1` calls.
- **1080P (30 FPS) → 4K (3840×2160) & 30→60 FPS benchmark summary on Apple M4 (16 GB, strength=0.7, zero model swaps)**:
  - **VERO 3D (23-block `Real-ESRGAN x4plus`)**: Baseline `55,724.9 ms/frame` (`0.018 FPS`, `~16,717 s` / 4h38m for 300 frames, `900` PNGs / `~6.04 GB` disk writes) → Optimized 2s preview `470.72 s` (`7,789.2 ms/f`, `7.15×` faster) and sustained 10s (300 frames, 47.5 min continuous passive cooling) `2,848.21 s` (`9,493.2 ms/f`, `5.87×` faster, `first 100f = 9,465.8 ms` vs `last 100f = 9,575.3 ms` = `1.16%` thermal drift, `0` PNGs, `1,025.9 MB` peak RSS, `300` frames, `10.000s`, `0.00 ms` A/V sync delta, `37.55 dB` PSNR / `1.31/255` MAE vs baseline ncnn 4K PNGs, `70.94 dB` Core ML FP16 vs PyTorch FP32).
  - **VERO 轻量 (`realesr-animevideov3`)**: Baseline `5,316.1 ms/frame` (`~1,595 s` for 300 frames) → Optimized 2s preview `24.24 s` (`2.48 FPS`, `394.4 ms/f`, `13.5×` faster, `90.8%` avg / `96%` max GPU util alongside ANE) and 3× consecutive 10s runs (900 frames): `180.49 s` / `181.15 s` / `189.84 s` (`8.4×–8.8×` faster, `0` PNGs, `thermal_peak = fair`).
  - **VERO 通用增强 (`realesr-general-x4v3`)**: Baseline `3,248.5 ms/frame` (`~975 s` for 300 frames) → Optimized 2s preview `43.28 s` (`1.39 FPS`, `706.7 ms/f`, `4.60×` faster, `93.7%` avg / `100%` max GPU util) and heat-soaked 10s (300 frames) `356.06 s` (`0.843 FPS`, `2.74×` faster, `0` PNGs).
  - **VERO 2D (`Real-CUGAN models-se`)**: Baseline `3,940.4 ms/frame` → Optimized `1,820.7 ms/frame` (`2.16×` faster, `95.8%` avg / `100%` max GPU util).
  - **VERO Pro (`RIFE v4.6`, 10s 1080p 30→60 FPS, 600 frames)**: Baseline `~115 s` (`5.2 out FPS`) → Optimized `37.25 s` (`16.11 out FPS`, `extract 1.19 s`, `infer+guard 33.27 s`, `VideoToolbox encode 2.78 s`, `89.6%` avg / `100%` max GPU util).
  - **All 6 Photo Core ML models (`1920×1080` input)**: `1.32×–1.57×` faster (`general` `9.08s→6.36s`, `quick` `1.39s→0.96s`, `anime` `3.08s→2.33s`, `light` `3.08s→1.99s`, `clean` `1.31s→0.93s`, `photo` `7.09s→4.51s`; PSNR `47.99–65.46 dB`).
- Hardware export verified on Apple M4 Media Engine for both `h264_videotoolbox` (MP4/H.264 + AAC, 4K `-q:v 82` PSNR `54.17 dB`) and `hevc_videotoolbox` (MP4/HEVC `hvc1` + AAC), with automatic fallback to `libx264` / `libx265`.

## Not verified on this host

- NVIDIA CUDA / TensorRT video paths: no NVIDIA GPU on the test hosts.
- Intel iGPU DirectML / QSV paths: no Intel iGPU on the test hosts.
- RIFE Practical-RIFE 4.26 weights: upstream distributes them through Google
  Drive/Baidu Netdisk; no official verified ncnn 4.26 runtime is
  available. VERO Pro uses the tested RIFE v4.6 fallback and discloses that version.
- Code signing / Apple notarization: Windows installer is unsigned; macOS bundle uses local ad-hoc `codesign` (`--sign -`) without an Apple Developer ID certificate or notarization.
