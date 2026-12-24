import os
import plistlib
from pathlib import Path

checkout = Path(SPECPATH).parent
stage = Path(os.environ["VERO_STAGE"])
with (checkout / "macOS" / "Info.plist").open("rb") as stream:
    info = plistlib.load(stream)

analysis = Analysis(
    [str(checkout / "macOS" / "run.py")], pathex=[str(checkout)],
    binaries=[], datas=[(str(checkout / "app/assets/logo.png"),"app/assets"),
                        (str(checkout / "app/assets/model_icons/*.png"),"app/assets/model_icons")],
    excludes=["app.worker","app.engine","app.face_engine",
              "onnxruntime","torch","tkinter","pytest","PySide6.QtTest",
              "PySide6.QtWebEngineCore","PySide6.QtWebEngineWidgets",
              "PySide6.QtWebEngineQuick","PySide6.QtQuick","PySide6.QtQml",
              "PySide6.QtQuick3D","PySide6.Qt3DCore","PySide6.QtPdf",
              "PySide6.QtCharts","PySide6.QtDataVisualization"])
pyz = PYZ(analysis.pure)
exe = EXE(pyz,analysis.scripts,[],exclude_binaries=True,name="VERO",console=False,
          target_arch="arm64",upx=False,strip=False)
coll = COLLECT(exe,analysis.binaries,analysis.datas,name="VERO",upx=False,strip=False)
app = BUNDLE(coll,name="VERO.app",icon=str(stage / "VERO.icns"),
             bundle_identifier=info["CFBundleIdentifier"],info_plist=info, version="1.0")
