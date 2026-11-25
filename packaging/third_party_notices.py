"""THIRD-PARTY-NOTICES.txt for the packages: the open-source software each one bundles, with its licence texts.

    python packaging/third_party_notices.py npm frontend/package-lock.json frontend/node_modules --out npm.txt
    python packaging/third_party_notices.py python --npm npm.txt --out dist/keevah/THIRD-PARTY-NOTICES.txt

The npm part lists the dashboard's production dependencies (its build and test tools aren't shipped). The Python
part lists Python itself and every package installed where the script runs: run it with the build environment's
interpreter. That includes PyInstaller, whose bootloader starts the app, and a few build tools that aren't bundled;
listing too much is harmless, missing something isn't. Standard library only.
"""
import argparse
import importlib.metadata
import json
import re
import sys
import sysconfig
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RULE = "-" * 78
LICENCE_FILE = re.compile(r"^(licen[cs]e|copying|notice|authors|copyright|patents)([.\-_].*)?$", re.IGNORECASE)
PSF = ("Python is distributed under the Python Software Foundation License Version 2 (PSF-2.0); "
       "see https://docs.python.org/3/license.html")


def _entry(title: str, texts: list[tuple[str, str]], fallback: str = "", inside: list[str] = ()) -> str:
    lines = [RULE, title, ""]
    if inside:
        lines += ["Compiled into it (from its SBOM):", *(f"  {line}" for line in inside), ""]
    for name, text in texts:
        if len(texts) > 1:
            lines += [f"[{name}]", ""]
        lines += [text.strip(), ""]
    if not texts:
        lines += [fallback or "The package ships no licence file; its licence is named above.", ""]
    return "\n".join(lines)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def npm_notices(lock_path: Path, node_modules: Path) -> str:
    """The production packages in package-lock.json (lockfile v2/v3) that npm installed in node_modules."""
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    entries, seen = [], set()
    for path, info in sorted(lock.get("packages", {}).items()):
        if not path.startswith("node_modules/") or info.get("dev") or info.get("link"):
            continue
        folder = node_modules.parent / path
        if not folder.is_dir():
            continue  # an optional package for another system: not installed, so not shipped
        manifest_file = folder / "package.json"
        manifest = json.loads(_read(manifest_file)) if manifest_file.is_file() else {}
        name = info.get("name") or manifest.get("name") or path.rsplit("node_modules/", 1)[1]
        version = info.get("version") or manifest.get("version", "")
        if (name, version) in seen:
            continue
        seen.add((name, version))
        licence = info.get("license") or manifest.get("license") or "licence not stated"
        texts = [(f.name, _read(f)) for f in sorted(folder.iterdir()) if f.is_file() and LICENCE_FILE.match(f.name)]
        entries.append(_entry(f"{name} {version} ({licence})", texts))
    return "\n".join(entries)


def _python_licence_file() -> Path | None:
    stdlib = Path(sysconfig.get_paths()["stdlib"])
    for candidate in (stdlib / "LICENSE.txt", Path(sys.base_prefix) / "LICENSE.txt",
                      Path(sys.base_prefix) / "share" / "doc" / "python3" / "LICENSE.txt"):
        if candidate.is_file():
            return candidate
    return None


def _licence_name(meta) -> str:
    expression = meta.get("License-Expression")
    if expression:
        return expression
    declared = (meta.get("License") or "").strip()
    if declared and len(declared) < 80 and "\n" not in declared:
        return declared
    classifiers = [c.split(" :: ")[-1] for c in meta.get_all("Classifier") or [] if c.startswith("License ::")]
    return ", ".join(classifiers) or "licence not stated"


def _licence_texts(dist) -> list[tuple[str, str]]:
    texts = []
    for file in dist.files or []:
        parts = Path(str(file)).parts
        in_metadata = any(part.endswith(".dist-info") for part in parts)
        if LICENCE_FILE.match(parts[-1]) and (in_metadata or len(parts) == 2):
            located = Path(dist.locate_file(file))
            if located.is_file():
                texts.append((parts[-1], _read(located)))
    if not texts:
        declared = (dist.metadata.get("License") or "").strip()
        if len(declared) >= 80 or "\n" in declared:  # some packages put the whole licence in the metadata
            texts.append(("License", declared))
    return texts


def _sbom_components(dist) -> list[str]:
    """What a wheel says it compiled in (CycloneDX SBOMs in .dist-info/sboms, PEP 770), such as Rust crates."""
    found = []
    for file in dist.files or []:
        parts = Path(str(file)).parts
        if len(parts) >= 2 and parts[-2] == "sboms" and parts[-1].endswith(".json"):
            try:
                sbom = json.loads(_read(Path(dist.locate_file(file))))
            except (OSError, ValueError):
                continue
            for component in sbom.get("components", []):
                licences = [entry.get("expression") or (entry.get("license") or {}).get("id")
                            or (entry.get("license") or {}).get("name") for entry in component.get("licenses", [])]
                licence = " AND ".join(filter(None, licences)) or "licence not stated"
                found.append(f"{component.get('name')} {component.get('version', '')} ({licence})")
    return sorted(set(found))


def python_notices() -> str:
    version = ".".join(map(str, sys.version_info[:3]))
    licence_file = _python_licence_file()
    entries = [_entry(f"Python {version} (PSF-2.0)", [("LICENSE.txt", _read(licence_file))] if licence_file else [],
                      PSF)]
    seen = set()
    for dist in sorted(importlib.metadata.distributions(), key=lambda d: (d.metadata["Name"] or "").lower()):
        name = dist.metadata["Name"]
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        texts = _licence_texts(dist)
        licence = _licence_name(dist.metadata)
        if licence == "licence not stated" and texts:
            licence = "licence text below"
        entries.append(_entry(f"{name} {dist.version} ({licence})", texts, inside=_sbom_components(dist)))
    return "\n".join(entries)


def font_notices() -> str:
    """The fonts embedded in report PDFs (backend/assets/fonts; SOURCES.txt there says where each came from)."""
    return _entry("Noto Sans, Noto Sans Arabic and Noto Sans Math (SIL Open Font License 1.1)",
                  [("OFL.txt", _read(ROOT / "backend/assets/fonts/OFL.txt"))])


def document(npm_part: str) -> str:
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    return "\n".join([
        f"Keevah {version}: third-party notices",
        "",
        "This Keevah package includes the open-source software listed below. Each is used under its own licence,",
        "reproduced here from the software itself where it ships one. Keevah itself is proprietary software.",
        "",
        "PYTHON AND PYTHON PACKAGES (the app, its server and the launcher)",
        "",
        python_notices(),
        "",
        "FONTS (embedded in report PDFs)",
        "",
        font_notices(),
        "",
        "DASHBOARD PACKAGES (npm; built into the dashboard's files)",
        "",
        npm_part.strip(),
        "",
    ])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    npm = commands.add_parser("npm", help="the dashboard's production npm packages")
    npm.add_argument("lock", type=Path)
    npm.add_argument("node_modules", type=Path)
    npm.add_argument("--out", type=Path, required=True)
    python = commands.add_parser("python", help="the whole file: Python's part, with the npm part added")
    python.add_argument("--npm", type=Path, required=True, help="the npm part, made by the npm command")
    python.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    if args.command == "npm":
        text = npm_notices(args.lock, args.node_modules)
    else:
        text = document(_read(args.npm))
    args.out.write_text(text, encoding="utf-8")
    print(f"Wrote {args.out} ({len(text.splitlines())} lines)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
