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

## Not verified on this host

- NVIDIA CUDA / TensorRT video paths: no NVIDIA GPU on the test host.
- Intel iGPU DirectML / QSV paths: no Intel iGPU on the test host.
- Apple Silicon Core ML video throughput and macOS packaging: no Mac host.
- RIFE Practical-RIFE 4.26 weights: upstream distributes them through Google
  Drive/Baidu Netdisk; no official verified Windows ncnn 4.26 runtime is
  available. VERO Pro uses the tested RIFE v4.6 fallback and discloses that version.
- Code signing: no trusted CA private key is present. No certificate or
  signature was fabricated. The installer remains unsigned until the publisher
  supplies a real code-signing certificate.
