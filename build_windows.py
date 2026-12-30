"""在 Windows x64 上生成单文件程序、带源码的交付包和 SHA-256 校验文件。"""
from hashlib import sha256
from importlib.metadata import distribution
from pathlib import Path
import subprocess
import sys
import sysconfig
from zipfile import ZIP_DEFLATED, ZipFile

from product import NAME, VERSION, WEB_FILES


ROOT = Path(__file__).resolve().parent
BUILD = ROOT / "build"
DIST = ROOT / "dist"
EXE = DIST / "MusicTag.exe"
PACKAGE = DIST / f"MusicTag-{VERSION}-windows-x64.zip"
SOURCES = (
    ".gitignore", "README.md", "README_FULL.md", "TUTORIAL.md", "docs/audit.md", "docs/windows.md",
    "start.bat", "requirements.txt", "build_windows.py", "product.py", *WEB_FILES,
    "app.py", "audio_tags.py", "cli.py", "history.py", "inspection.py", "library.py", "matching.py",
    "providers.py", "scrape.py", "search_cache.py", "add_cover.py", "add_cover_lyric.py", "audit.py",
    "batch_scrape.py", "fill_all.py", "fill_lyric.py", "retry_failed.py",
)


def build_exe():
    from PyInstaller.utils.win32 import versioninfo as vi

    numbers = (*map(int, VERSION.split(".")), 0)
    info = vi.VSVersionInfo(
        vi.FixedFileInfo(filevers=numbers, prodvers=numbers),
        [vi.StringFileInfo([vi.StringTable("080404B0", [
            vi.StringStruct("FileDescription", f"{NAME} 音乐刮削工具"),
            vi.StringStruct("ProductName", NAME),
            vi.StringStruct("InternalName", EXE.stem),
            vi.StringStruct("OriginalFilename", EXE.name),
            vi.StringStruct("FileVersion", VERSION),
            vi.StringStruct("ProductVersion", VERSION),
        ])]), vi.VarFileInfo([vi.VarStruct("Translation", [2052, 1200])])])
    BUILD.mkdir(exist_ok=True)
    resource = BUILD / "version.txt"
    resource.write_text(str(info), encoding="utf-8")
    command = [
        sys.executable, "-m", "PyInstaller", "--onefile", "--console", "--noupx",
        "--name", EXE.stem, "--specpath", str(BUILD), "--workpath", str(BUILD),
        "--distpath", str(DIST), "--icon", str(ROOT / "favicon.ico"), "--version-file", str(resource),
    ]
    for name in WEB_FILES:
        command.extend(["--add-data", f"{ROOT / name}:."])
    subprocess.run([*command, str(ROOT / "app.py")], cwd=ROOT, check=True)


def add_notices(archive):
    prefix = Path(sys.base_prefix)
    archive.write(prefix / "LICENSE.txt", "licenses/Python/LICENSE.txt")
    for library in ("tcl", "tk"):
        root = prefix / "tcl"
        bundled = sorted(root.glob(f"lib{library}*.zip"))
        dest = f"licenses/{library}/license.terms"
        if bundled:
            with ZipFile(bundled[-1]) as z:
                archive.writestr(dest, z.read(f"{library}_library/license.terms"))
        else:
            archive.write(next(root.glob(f"{library}*/license.terms")), dest)
    versions = [f"Python=={sys.version.split()[0]}"]
    for name in ("requests", "urllib3", "idna", "certifi", "charset-normalizer", "mutagen",
                 "Pillow", "pycryptodome", "pyinstaller", "packaging", "setuptools"):
        package = distribution(name)
        versions.append(f"{name}=={package.version}")
        for path in package.files or []:
            if not path.name.lower().startswith(("license", "notice", "copying")):
                continue
            if any(part.endswith(".dist-info") for part in path.parts):
                archive.write(package.locate_file(path), f"licenses/{name}/{path.as_posix()}")
    archive.writestr("licenses/versions.txt", "\n".join(versions) + "\n")


def prepare_zip():
    with ZipFile(PACKAGE, "w", compression=ZIP_DEFLATED) as archive:
        archive.write(EXE, EXE.name)
        archive.write(ROOT / "docs/windows.md", "使用说明.txt")
        for name in SOURCES:
            archive.write(ROOT / name, "source/" + name)
        for pattern in ("test_*.py", "test_*.js", "check_windows_exe.py"):
            for test in sorted((ROOT / "tests").glob(pattern)):
                archive.write(test, "source/tests/" + test.name)
        add_notices(archive)
    with ZipFile(PACKAGE) as archive:
        if bad := archive.testzip():
            raise RuntimeError(f"交付包校验失败：{bad}")
    checks = [f"{sha256(path.read_bytes()).hexdigest()}  {path.name}" for path in (EXE, PACKAGE)]
    PACKAGE.with_suffix(".sha256").write_text("\n".join(checks) + "\n", encoding="utf-8")
    print("\n".join(checks))


if __name__ == "__main__":
    if sysconfig.get_platform() != "win-amd64":
        raise SystemExit("请用 Windows x64 版 Python 构建。")
    build_exe()
    prepare_zip()
