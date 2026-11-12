# PyInstaller spec for the Keevah packages: a one-folder console app named keevah (the console shows the log).
#
# From the project folder, with the dashboard built first (cd frontend && npm ci && npm run build):
#     pip install -r requirements.txt -r packaging/requirements-build.txt
#     pyinstaller --noconfirm --clean packaging/keevah.spec
# The app is then in dist/keevah/. packaging/smoke_test.py checks it.
#
# In the package the Keevah folder (PROJECT_DIR in backend/config.py) is the bundle, keevah/_internal. The app
# only reads from it: frontend/dist (backend/spa.py) and pyproject.toml (system_status.app_version). Everything it
# writes goes to the data folder, through the paths the launcher puts in keevah.env.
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
hiddenimports = (collect_submodules("uvicorn") + collect_submodules("passlib.handlers")
                 + ["smbclient", "smbprotocol", "boto3", "botocore"])
datas += collect_data_files("botocore") + collect_data_files("boto3")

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
