# FFmpeg redistribution information

VERO for Windows bundles the official static executables `ffmpeg.exe` and
`ffprobe.exe` from **FFmpeg 9.0.1 essentials_build**, published by Gyan Doshi.

- Project: https://ffmpeg.org/
- Binary distributor: https://www.gyan.dev/ffmpeg/builds/
- Corresponding source archive: https://ffmpeg.org/releases/ffmpeg-9.0.1.tar.xz
- Build configuration in the bundled executable includes `--enable-gpl` and
  `--enable-version3`.
- Bundled license: `runtime/video/windows/ffmpeg/LICENSE`
- Bundled build notes: `runtime/video/windows/ffmpeg/README.txt`

VERO calls the executables as separate local processes for audio/video probing,
frame extraction, H.264/H.265/AAC encoding and MP4/MKV muxing. VERO does not
modify the FFmpeg code. The VERO application source remains MIT-licensed; the
bundled FFmpeg executable retains its own GPLv3 terms.
