# PyInstaller build recipe. Run through installer/build.ps1 (on Windows), not by hand.
# Produces dist/PriceChangeExplainer/ : PriceChangeExplainer.exe + _internal/ (Python, libraries,
# the app code, the prompt and the sample data). No key, no .env, no tests, no real company data.
# -*- mode: python ; coding: utf-8 -*-
import os
from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
SRC = os.path.join(ROOT, "src")

datas = []
datas += collect_data_files("streamlit")          # the web page files Streamlit serves
datas += copy_metadata("streamlit")
datas += collect_data_files("altair")              # chart schemas
datas += [
    (os.path.join(SRC, "*.py"), "src"),             # app.py is run as a script by Streamlit
    (os.path.join(ROOT, "prompts"), "prompts"),
    (os.path.join(ROOT, "sample_data", "exports"), os.path.join("sample_data", "exports")),
    (os.path.join(ROOT, "sample_data", "company_files"), os.path.join("sample_data", "company_files")),
]

hiddenimports = collect_submodules("streamlit") + ["tkinter", "tkinter.filedialog"]

a = Analysis(
    [os.path.join(SRC, "launcher.py")],
    pathex=[SRC],
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["pytest", "evaluate", "cost_report", "matplotlib", "IPython"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="PriceChangeExplainer",
    console=True,            # the window shows the address; closing it stops the system
)
coll = COLLECT(exe, a.binaries, a.datas, name="PriceChangeExplainer")
