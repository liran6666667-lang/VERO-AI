"""PyInstaller entry point: runs VERO and logs startup failures."""

import sys
import traceback


def main():
    if "--video-selftest" in sys.argv:
        import tempfile
        from pathlib import Path

        from PIL import Image, ImageDraw
        from app import video_catalog, video_engines

        model = video_catalog.by_id("vero-pro", "interpolate")
        if not video_catalog.is_ready(model):
            return 2
        with tempfile.TemporaryDirectory(prefix="vero-video-selftest-") as value:
            root = Path(value)
            source = root / "frames"
            source.mkdir()
            for index in range(2):
                image = Image.new("RGB", (64, 48), (24, 32, 48))
                draw = ImageDraw.Draw(image)
                draw.rectangle(
                    (8 + index * 16, 10, 24 + index * 16, 30),
                    fill=(232, 205, 72),
                )
                image.save(source / f"frame_{index + 1:08d}.png")
            info = type("Info", (), {"fps": 24.0, "width": 64, "height": 48})()
            outcome = video_engines.run_rife(
                source, root / "work", info, model,
                {
                    "factor": 2, "transition_protection": False,
                    "duplicate_detection": False, "performance": "低显存",
                },
                gpu=False,
            )
            return 0 if outcome.frame_count == 4 else 3
    if "--selftest" in sys.argv:
        from app import models, video_catalog
        from app.hardware import detect
        detect()
        image_ready = all(models.is_ready(m) for m in models.CATALOG)
        video_ready = True
        if sys.platform == "win32":
            video_ready = bool(video_catalog.models_for("interpolate"))
            video_ready = video_ready and bool(video_catalog.models_for("upscale"))
            video_ready = video_ready and all(
                video_catalog.ffmpeg_tool(name) is not None
                for name in ("ffmpeg", "ffprobe")
            )
        return 0 if image_ready and video_ready else 2
    try:
        from app.main import main as run
        return run()
    except Exception:
        from app.paths import user_dir
        try:
            (user_dir() / "startup-error.log").write_text(
                traceback.format_exc(), encoding="utf-8")
        except OSError:
            pass
        raise


if __name__ == "__main__":
    sys.exit(main())
