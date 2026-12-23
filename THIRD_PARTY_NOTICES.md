# Third-party notices

VERO source code is licensed under the root `LICENSE` file. Third-party
software and model weights remain under their respective licenses.

## Runtime dependencies

| Component | Project | License note |
| --- | --- | --- |
| PySide6 / Qt | https://doc.qt.io/qtforpython-6/ | LGPL-3.0/GPL-3.0/commercial, depending on distribution |
| NumPy | https://numpy.org/ | BSD-3-Clause |
| Pillow | https://python-pillow.org/ | HPND |
| ONNX Runtime DirectML | https://github.com/microsoft/onnxruntime | MIT |
| DirectML | https://github.com/microsoft/DirectML | Microsoft distribution terms |

## Bundled video runtimes

| Component | Project | License note |
| --- | --- | --- |
| RIFE ncnn Vulkan | https://github.com/nihui/rife-ncnn-vulkan | MIT; license text is included in `runtime/video/windows/rife/LICENSE` |
| Real-CUGAN ncnn Vulkan | https://github.com/nihui/realcugan-ncnn-vulkan | MIT; license text is included in `runtime/video/windows/realcugan/LICENSE` |
| Real-ESRGAN ncnn Vulkan | https://github.com/xinntao/Real-ESRGAN-ncnn-vulkan | MIT wrapper; license text is included in `runtime/video/windows/realesrgan/LICENSE` |
| ncnn | https://github.com/Tencent/ncnn | BSD-3-Clause; notices are retained by the upstream runtimes |
| FFmpeg 9.0.1 essentials | https://ffmpeg.org/ and https://www.gyan.dev/ffmpeg/builds/ | The bundled build is configured with `--enable-gpl` and `--enable-version3`; license and build information are included under `runtime/video/windows/ffmpeg/` |
| Vulkan / MoltenVK | https://www.khronos.org/vulkan/ | Runtime components are distributed under the applicable Khronos/Apache notices |

FFmpeg source and rebuild information is listed in [FFMPEG_SOURCE.md](FFMPEG_SOURCE.md).
The Windows installer must continue to include the license files alongside the
bundled executables when redistributed.

## Development and packaging dependencies

| Component | Project | License note |
| --- | --- | --- |
| PyInstaller | https://pyinstaller.org/ | GPL-2.0-or-later with bootloader exception |
| PyTorch | https://pytorch.org/ | BSD-style |
| ONNX | https://github.com/onnx/onnx | Apache-2.0 |
| einops | https://github.com/arogozhnikov/einops | MIT |
| NSIS | https://nsis.sourceforge.io/ | zlib/libpng-style license with exceptions |

## Model weights

Model weights are not included in this repository. See `MODELS.md` for the
official source, license note, expected filename, size and SHA256 checksum of
each required model.

Redistributing GFPGAN, CodeFormer or the SCRFD pretrained detector may require
separate permission from the model publisher. Keep those files out of the MIT
source repository unless their upstream terms explicitly allow redistribution.
