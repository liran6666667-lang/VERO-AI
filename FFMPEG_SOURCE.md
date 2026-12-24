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

## macOS (Apple Silicon arm64)

VERO for Mac builds unmodified `ffmpeg` and `ffprobe` (`arm64`, deployment target
macOS 13.3) directly from the official upstream archives in `macOS/Tools/ffmpeg.sh`
with SHA-256 verification:

- FFmpeg 8.0.1: https://ffmpeg.org/releases/ffmpeg-8.0.1.tar.xz (`05ee0b03119b45c0bdb4df654b96802e909e0a752f72e4fe3794f487229e5a41`)
- x264 (`31e19f92`): https://code.videolan.org/videolan/x264/-/archive/31e19f92f00c7003fa115047ce50978bc98c3a0d/x264-31e19f92f00c7003fa115047ce50978bc98c3a0d.tar.bz2 (`01a4acb74eea1118c3aa96c3e18ee3384bc1f2bc670f31fb0f63be853e4d9d08`)
- x265 3.6: https://bitbucket.org/multicoreware/x265_git/downloads/x265_3.6.tar.gz (`663531f341c5389f460d730e62e10a4fcca3428ca2ca109693867bc5fe2e2807`)
- Configured with `--enable-gpl --enable-version3 --enable-videotoolbox --enable-audiotoolbox --enable-libx264 --enable-libx265 --disable-network`.
- Bundled licenses inside `VERO.app/Contents/Resources/Licenses/`: `FFmpeg-GPLv3.txt`, `x264.txt`, `x265.txt`, `GPL-3.0.txt`.
