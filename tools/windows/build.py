"""Run with a clean Windows x64 environment: python -m tools.windows.build."""

import base64
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import zipfile
from importlib.metadata import distribution
from pathlib import Path
from urllib.request import urlopen

from PyInstaller.utils.win32 import versioninfo as vi
from PyQt6.QtCore import QBuffer, QIODevice, Qt
from PyQt6.QtGui import QImage, QPainter
from PyQt6.QtSvg import QSvgRenderer

from app import __version__

ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / "build" / "windows"
TOOLS = ROOT / "build" / "tooling"
NAME = "OCS-AI-Search"
PAYLOAD = BUILD / "payload" / NAME
DIST = ROOT / "dist"


def installer_tools() -> Path:
    """Cache the compiler and its matching Simplified Chinese translation by SHA-256."""
    TOOLS.mkdir(parents=True, exist_ok=True)
    archive = TOOLS / "inno-full.zip"
    if not archive.exists():
        url = "https://api.nuget.org/v3-flatcontainer/tools.innosetup/6.4.3/tools.innosetup.6.4.3.nupkg"
        with urlopen(url, timeout=120) as response:
            archive.write_bytes(response.read())
    verify(archive, "9d67a2b1155ca5bc825475ceb907aa357c5feb42e474cfd5347eddeef5ad92a5")
    with zipfile.ZipFile(archive) as package:
        package.extractall(TOOLS / "inno")
    language = TOOLS / "zh-inno.isl"
    if not language.exists():
        url = (
            "https://api.github.com/repos/jrsoftware/issrc/contents/Files/Languages/"
            "Unofficial/ChineseSimplified.isl?ref=is-6_4_3"
        )
        with urlopen(url, timeout=30) as response:
            language.write_bytes(base64.b64decode(json.load(response)["content"]))
    verify(language, "dceca9fea16ea057a64012ac8744a1eca7dc6ce3187d0c8991accbb539f2d4a0")
    return TOOLS / "inno/tools/ISCC.exe"


def verify(path: Path, expected: str) -> None:
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError(f"SHA-256 mismatch: {path}")


def bundle_python() -> None:
    """Install a relocatable interpreter with Qt, independent of the frozen application."""
    archive = TOOLS / "cpython311.zip"
    if not archive.exists():
        url = "https://www.python.org/ftp/python/3.11.9/python-3.11.9-embed-amd64.zip"
        with urlopen(url, timeout=120) as response:
            archive.write_bytes(response.read())
    verify(archive, "009d6bf7e3b2ddca3d784fa09f90fe54336d5b60f0e0f305c37f400bf83cfd3b")
    runtime = PAYLOAD / "python"
    with zipfile.ZipFile(archive) as package:
        package.extractall(runtime)
    (runtime / "python311._pth").write_text(
        "python311.zip\n.\nLib/site-packages\n", encoding="ascii"
    )
    library = runtime / "Lib/site-packages"
    for name in ("PyQt6", "PyQt6-Qt6", "PyQt6-sip"):
        for entry in distribution(name).files:
            path = Path(entry)
            if path.is_absolute() or ".." in path.parts or "__pycache__" in path.parts:
                continue
            if path.parts[0] != "PyQt6" and not path.parts[0].endswith(".dist-info"):
                continue
            if path.name in {"direct_url.json", "RECORD", "INSTALLER", "REQUESTED"}:
                continue
            target = library / path
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(entry.locate(), target)
    subprocess.run(
        [runtime / "python.exe", "-B", ROOT / "tools/windows/check_runtime.py"],
        cwd=runtime,
        env={**os.environ, "PATH": str(Path(os.environ["SystemRoot"]) / "System32")},
        check=True,
        timeout=30,
    )


def make_icon() -> None:
    """Package the application's scan-search SVG as a multi-resolution Windows icon."""
    svg = (ROOT / "app/gui/icons/scan-search.svg").read_bytes()
    renderer = QSvgRenderer(svg.replace(b"currentColor", b"#0f6cbd"))
    sizes = (16, 20, 24, 32, 40, 48, 64, 128, 256)
    directory = bytearray(struct.pack("<HHH", 0, 1, len(sizes)))
    data = bytearray()
    for size in sizes:
        image = QImage(size, size, QImage.Format.Format_ARGB32)
        image.fill(Qt.GlobalColor.transparent)
        with QPainter(image) as painter:
            renderer.render(painter)
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if not image.save(buffer, "PNG"):
            raise RuntimeError("Cannot encode icon")
        png = bytes(buffer.data())
        offset = 6 + 16 * len(sizes) + len(data)
        directory.extend(
            struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(png), offset)
        )
        data.extend(png)
    (BUILD / "app.ico").write_bytes(directory + data)


def make_version_info() -> None:
    version = tuple(map(int, __version__.split("."))) + (0,)
    strings = {
        "CompanyName": "OCS AI Search",
        "FileDescription": "OCS AI Search",
        "FileVersion": __version__,
        "OriginalFilename": NAME + ".exe",
        "ProductName": "OCS AI Search",
        "ProductVersion": __version__,
    }
    table = vi.StringTable("040904B0", [vi.StringStruct(k, v) for k, v in strings.items()])
    info = vi.VSVersionInfo(
        ffi=vi.FixedFileInfo(filevers=version, prodvers=version),
        kids=[
            vi.StringFileInfo([table]),
            vi.VarFileInfo([vi.VarStruct("Translation", [1033, 1200])]),
        ],
    )
    (BUILD / "version.txt").write_text(str(info), encoding="utf-8")


def collect_licenses() -> None:
    licenses = PAYLOAD / "licenses"
    licenses.mkdir(exist_ok=True)
    shutil.copyfile(ROOT / "LICENSE", licenses / "OCS-AI-Search-GPL-3.0.txt")
    shutil.copyfile(Path(sys.base_prefix) / "LICENSE.txt", licenses / "Python.txt")
    shutil.copyfile(ROOT / "app/gui/icons/LICENSE", licenses / "Lucide.txt")
    shutil.copyfile(TOOLS / "inno/tools/license.txt", licenses / "InnoSetup.txt")
    packages = (
        "PyQt6 PyQt6-Qt6 PyQt6-sip pyinstaller annotated-types anyio certifi click fastapi "
        "h11 httpcore httpx idna pydantic pydantic-core python-dotenv starlette typing-extensions uvicorn"
    )
    for name in packages.split():
        package = distribution(name)
        license_file = next(
            p for p in package.files if p.name.lower().startswith(("license", "copying"))
        )
        shutil.copyfile(license_file.locate(), licenses / f"{name}-{package.version}.txt")


def main() -> None:
    if sys.version_info[:2] != (3, 11) or sys.maxsize < 2**32 or sys.prefix == sys.base_prefix:
        raise SystemExit("Use a dedicated Windows x64 Python 3.11 virtual environment")
    os.chdir(ROOT)
    compiler = installer_tools()
    BUILD.mkdir(parents=True, exist_ok=True)
    make_icon()
    make_version_info()
    subprocess.run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            "--windowed",
            "--onedir",
            "--log-level",
            "WARN",
            "--noupx",
            "--name",
            NAME,
            "--icon",
            str(BUILD / "app.ico"),
            "--version-file",
            str(BUILD / "version.txt"),
            "--specpath",
            str(BUILD),
            "--workpath",
            str(BUILD / "work"),
            "--distpath",
            str(PAYLOAD.parent),
            "--paths",
            str(ROOT),
            "--add-data",
            f"{ROOT / 'ocs-config.json'};.",
            "--add-data",
            f"{ROOT / 'app/gui/icons/*.svg'};app/gui/icons",
            "--add-data",
            f"{ROOT / 'app/gui/assets/optics.png'};app/gui/assets",
            "--add-data",
            f"{ROOT / 'docs/releases/*.md'};docs/releases",
            str(ROOT / "app/gui/__main__.py"),
        ],
        check=True,
    )
    collect_licenses()
    bundle_python()
    shutil.copyfile(ROOT / "app/services/delta.py", PAYLOAD / "OCS-Updater.py")
    shutil.copyfile(ROOT / "ocs-config.json", PAYLOAD / "ocs-config.json")
    for name in ("README.md", "README.en.md"):
        readme = (ROOT / name).read_text(encoding="utf-8")
        readme = readme.replace("docs/icon.png", "_internal/app/gui/icons/scan-search.svg")
        readme = readme.replace(
            "(.env.example)", "(https://github.com/mete0rxsc/OCS-AI-Search/blob/main/.env.example)"
        )
        (PAYLOAD / name).write_text(readme, encoding="utf-8", newline="\n")
    for item in PAYLOAD.rglob("*"):
        if (
            item.name.startswith(".env")
            or ".sqlite3" in item.name
            or item.suffix in {".log", ".db"}
        ):
            raise ValueError(f"Unexpected user data in build: {item.name}")
    subprocess.run(
        [compiler, "/Q", f"/DPayload={PAYLOAD}", ROOT / "tools/windows/setup.iss"], check=True
    )
    setup = DIST / f"{NAME}-{__version__}-windows-x64-Setup.exe"
    digest = hashlib.sha256(setup.read_bytes()).hexdigest()
    setup.with_suffix(".exe.sha256").write_text(f"{digest}  {setup.name}\n", encoding="ascii")
    print(setup, digest)


if __name__ == "__main__":
    main()
