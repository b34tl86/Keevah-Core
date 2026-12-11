# PyInstaller spec for the Keevah packages: a one-folder console app named keevah (the console shows the log).
#
# From the project folder, with the dashboard built first (cd frontend && npm ci && npm run build):
#     pip install -r requirements.txt -r packaging/requirements-build.txt
#     pyinstaller --noconfirm --clean packaging/keevah.spec
# The app is then in dist/keevah/. packaging/smoke_test.py checks it.
#
# In the package the Keevah folder (PROJECT_DIR in backend/config.py) is the bundle, keevah/_internal. The app
# only reads from it: frontend/dist (backend/spa.py), pyproject.toml (system_status.app_version),
# backend/assets/fonts (report PDFs), and docs/ and backend/guide (About Keevah's manuals and feature cards).
# Everything it writes goes to the data folder, through the paths the launcher puts in keevah.env.
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

ROOT = Path(SPECPATH).parent
DIST = ROOT / "frontend" / "dist"
if not (DIST / "index.html").is_file():
    raise SystemExit("Build the dashboard first: cd frontend && npm ci && npm run build")

datas = [
    (str(DIST), "frontend/dist"),
    (str(ROOT / "pyproject.toml"), "."),
]
# Looked up by name at run time: pydantic checks email-validator's version when an email field is first built,
# and google-genai reads its own version.
datas += copy_metadata("email-validator") + copy_metadata("google-genai")

# backend and telephony are found through the launcher's imports (backend.main, telephony.server). These are
# loaded by name, which PyInstaller can't follow: uvicorn's loop, protocol and lifespan classes, and the
# passlib handler behind CryptContext(schemes=["bcrypt"]). The backup locations load smbclient and boto3 only when
# a share or a bucket is used; botocore reads its service models from data files.
# reportlab's pdfbase._fontdata loads its encodings and widths by name. Uploaded fonts (backend/services/font_check.py,
# run as `keevah _fontcheck`): fontTools loads each table's module by its tag (ttLib.getTableModule). It lists them for
# freezers (tables._moduleFinderHint); collected here too, so none is ever missed. brotli, and what the self-check
# builds its font with, are plain imports PyInstaller follows.
hiddenimports = (collect_submodules("uvicorn") + collect_submodules("passlib.handlers")
                 + ["smbclient", "smbprotocol", "boto3", "botocore"] + collect_submodules("reportlab.pdfbase")
                 + collect_submodules("fontTools.ttLib.tables"))
datas += collect_data_files("botocore") + collect_data_files("boto3")
# Report downloads: the fonts embedded in PDFs, and reportlab's and arabic_reshaper's data files.
datas += ([(str(ROOT / "backend" / "assets" / "fonts"), "backend/assets/fonts")]
          + collect_data_files("reportlab") + collect_data_files("arabic_reshaper"))
# About Keevah (#62): the two manuals the help chat answers from and the reading view shows, and the steps and feature
# cards (backend/services/guide_corpus.py reads them from the bundle). The self-check loads them.
datas += [(str(ROOT / "docs" / "admin-and-settings.md"), "docs"), (str(ROOT / "docs" / "using-keevah.md"), "docs"),
          (str(ROOT / "backend" / "guide"), "backend/guide")]

a = Analysis(
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[str(ROOT)],
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "pytest", "IPython"],
    noarchive=False,
)
pyz = PYZ(a.pure)
# Debug symbols: the package holds release builds only (Python's own, and the libraries' wheels), no .pdb files or
# source maps; packaging/check_release_artifact.py checks every package before it is uploaded. The binaries are not
# stripped further (strip=False): strip is known to corrupt libraries that wheels patched with patchelf (numpy's),
# and on macOS it breaks the binaries' signatures. What it would remove is symbol names, not code or secrets.
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="keevah",
    console=True,
    strip=False,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="keevah", strip=False, upx=False)
