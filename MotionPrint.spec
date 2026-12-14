# PyInstaller spec for Motion Print - Windows and Linux.   Build:  pyinstaller --noconfirm --clean MotionPrint.spec
import sys
from PyInstaller.utils.hooks import collect_submodules

is_win = sys.platform.startswith("win")
hidden = collect_submodules("motionprint") + ["openpyxl", "motionprint.printing.windows", "motionprint.printing.linux"]
hidden += ["win32print", "win32api", "win32con"] if is_win else ["cups"]
a = Analysis(["main.py"], pathex=["."],
             datas=[("assets/logo.png", "assets"), ("assets/logo_small.png", "assets"),
                    ("assets/logo_icon.png", "assets"), ("assets/icon.ico", "assets")],
             hiddenimports=hidden,
             excludes=["tkinter", "matplotlib", "pandas", "scipy", "numpy", "IPython", "pytest", "PIL", "setuptools", "pkg_resources", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtQml", "PySide6.QtQuick",
                       "PySide6.Qt3DCore", "PySide6.QtMultimedia", "PySide6.QtCharts", "PySide6.QtDataVisualization",
                       "PySide6.QtPdf", "PySide6.QtPdfWidgets", "PySide6.QtSql", "PySide6.QtTest", "PySide6.QtNetwork"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="MotionPrint", console=False, icon="assets/icon.ico")
coll = COLLECT(exe, a.binaries, a.datas, name="MotionPrint")
