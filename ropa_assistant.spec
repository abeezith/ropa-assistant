# PyInstaller spec. Build:  pyinstaller ropa_assistant.spec            -> dist/ROPA-Assistant.exe (one file)
#                           set ROPA_ONEDIR=1 && pyinstaller ropa_assistant.spec -> dist/ROPA-Assistant/ (faster start)
import os
from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_dynamic_libs, collect_submodules, copy_metadata

ONEDIR = os.environ.get("ROPA_ONEDIR") == "1"
import glob
datas = [("ui/index.html", "ui"), ("assets/org_defaults.json", "assets"), ("assets/icon.ico", "assets"), ("assets/icon.png", "assets")]
# The organisation's template is bundled only in private/local builds (it is git-ignored, so CI builds never contain it).
datas += [(t, "assets") for t in glob.glob("assets/ROPA_Template*.xlsx")]
binaries, hidden = [], []
for pkg in ("rapidocr_onnxruntime", "pypdfium2", "pypdfium2_raw", "extract_msg", "webview"):
    d, b, h = collect_all(pkg)
    datas += d; binaries += b; hidden += h
for pkg in ("clr_loader", "pythonnet"):  # WebView2 bridge on Windows (absent elsewhere)
    try:
        d, b, h = collect_all(pkg)
        datas += d; binaries += b; hidden += h
    except Exception:
        pass
datas += collect_data_files("docx") + collect_data_files("pptx")
binaries += collect_dynamic_libs("onnxruntime")
datas += copy_metadata("keyring")
hidden += collect_submodules("keyring.backends") + ["truststore", "xlrd", "clr", "tkinter",
                                                     "win32ctypes.core", "win32ctypes.pywin32.win32cred"]

a = Analysis(["app.py"], pathex=["."], binaries=binaries, datas=datas, hiddenimports=hidden,
             excludes=["matplotlib", "scipy", "pandas", "IPython", "pytest", "PyQt5", "PyQt6", "PySide2", "PySide6"],
             noarchive=False)
pyz = PYZ(a.pure)
common = dict(name="ROPA-Assistant", debug=False, strip=False, upx=False, console=False, icon="assets/icon.ico")
if ONEDIR:
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, **common)
    coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="ROPA-Assistant")
else:
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], runtime_tmpdir=None, **common)
