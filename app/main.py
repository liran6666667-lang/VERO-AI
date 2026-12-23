import sys
import traceback
from pathlib import Path

from .hardware import detect
from .ui import run


def main():
    try:
        hw = detect()
        app, win = run(hw)
        return app.exec()
    except Exception:
        logs = Path(__file__).resolve().parent.parent / "logs"
        logs.mkdir(exist_ok=True)
        (logs / "error.log").write_text(traceback.format_exc(), encoding="utf-8")
        raise


if __name__ == "__main__":
    sys.exit(main())
