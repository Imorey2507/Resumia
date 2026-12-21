"""Build a Windows x64 deployment ZIP without copying local accounts or secrets."""

import argparse
import hashlib
import io
import json
import shutil
import subprocess
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from release_safety import check_release

ROOT = Path(__file__).resolve().parents[1]
PACKAGE_NAME = "Resumia-2.0.0-windows-x64"
TOOLS = [
    {
        "name": "WinSW.NET462.exe",
        "version": "2.15.0",
        "url": "https://github.com/winsw/winsw/releases/download/v2.15.0/WinSW.NET462.exe",
        "sha256": "ebe20e08107b2bb0b27125d22aee432018b1a55f33fb2f4d9acc678328d0515b",
        "destination": "deploy/windows/ResumiaService.exe",
    },
    {
        "name": "uv-x86_64-pc-windows-msvc.zip",
        "version": "0.14.0",
        "url": "https://github.com/astral-sh/uv/releases/download/0.14.0/uv-x86_64-pc-windows-msvc.zip",
        "sha256": "4599e5fcab7f4eb1c1524c2ead0a95f825971b5d32015cdc22477193b4b7e27f",
        "destination": "deploy/windows/tools/uv.exe",
    },
]
LICENSES = {
    "WinSW-LICENSE.txt": "https://raw.githubusercontent.com/winsw/winsw/v2.15.0/LICENSE.txt",
    "uv-LICENSE-MIT.txt": "https://raw.githubusercontent.com/astral-sh/uv/0.14.0/LICENSE-MIT",
    "uv-LICENSE-APACHE.txt": "https://raw.githubusercontent.com/astral-sh/uv/0.14.0/LICENSE-APACHE",
}


def download(url):
    request = urllib.request.Request(url, headers={"User-Agent": "Resumia-packager"})
    with urllib.request.urlopen(request, timeout=120) as response:
        return response.read()


def copy_file(source, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)


def copy_sources(source, destination, extensions):
    for path in sorted(source.rglob("*")):
        if not path.is_file() or path.suffix not in extensions:
            continue
        if "__pycache__" in path.parts:
            continue
        relative = path.relative_to(source)
        copy_file(path, destination / relative)


def bundle_tools(package, cache):
    cache.mkdir(parents=True, exist_ok=True)
    for tool in TOOLS:
        cached = cache / tool["name"]
        if not cached.exists():
            print("Downloading " + tool["name"], flush=True)
            cached.write_bytes(download(tool["url"]))
        content = cached.read_bytes()
        actual = hashlib.sha256(content).hexdigest()
        if actual != tool["sha256"]:
            raise ValueError("Tool checksum mismatch; remove cached file: " + str(cached))
        destination = package / tool["destination"]
        destination.parent.mkdir(parents=True, exist_ok=True)
        if tool["name"].endswith(".zip"):
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                candidates = []
                for name in archive.namelist():
                    if Path(name).name == "uv.exe":
                        candidates.append(name)
                if len(candidates) != 1:
                    raise ValueError("Expected exactly one uv.exe in the upstream ZIP.")
                destination.write_bytes(archive.read(candidates[0]))
        else:
            destination.write_bytes(content)
    metadata = json.dumps(TOOLS, indent=2) + "\n"
    (package / "THIRD_PARTY_TOOLS.json").write_text(metadata, encoding="utf-8")
    for name, url in LICENSES.items():
        cached = cache / name
        if not cached.exists():
            cached.write_bytes(download(url))
        copy_file(cached, package / "licenses" / name)


def bundle_frontend_notices(package):
    # Include license files for installed npm packages, including build dependencies.
    modules = ROOT / "frontend" / "node_modules"
    for metadata in sorted(modules.rglob("package.json")):
        if metadata.parent.name == "node_modules":
            continue
        details = json.loads(metadata.read_text(encoding="utf-8"))
        relative = metadata.parent.relative_to(modules)
        notice = package / "licenses" / "npm" / relative
        notice.mkdir(parents=True, exist_ok=True)
        summary = {
            "name": details.get("name"),
            "version": details.get("version"),
            "license": details.get("license"),
        }
        (notice / "package.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        for path in sorted(metadata.parent.iterdir()):
            if not path.is_file():
                continue
            if path.name.lower().startswith(("license", "licence", "notice", "copying")):
                copy_file(path, notice / path.name)


def write_manifest(package):
    lines = []
    for path in sorted(package.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(package).as_posix()
        checksum = hashlib.sha256(path.read_bytes()).hexdigest()
        lines.append(checksum + "  " + relative)
    (package / "SHA256SUMS.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def build(output, skip_frontend_build=False):
    if not skip_frontend_build:
        npm = shutil.which("npm.cmd") or shutil.which("npm")
        if npm is None:
            raise RuntimeError("Node.js/npm is required on the build machine.")
        subprocess.run([npm, "ci"], cwd=ROOT / "frontend", check=True)
        subprocess.run([npm, "run", "build"], cwd=ROOT / "frontend", check=True)
    if not (ROOT / "frontend" / "dist" / "index.html").is_file():
        raise RuntimeError("Missing frontend build. Run npm ci and npm run build first.")
    output.mkdir(parents=True, exist_ok=True)
    cache = ROOT / ".build" / "windows-tools"
    with tempfile.TemporaryDirectory(prefix="afi-package-") as directory:
        package = Path(directory) / PACKAGE_NAME
        package.mkdir()
        files = [
            "LICENSE", "NOTICE",
            ".env.example", "start_service.bat", "stop_service.bat",
            "backend/pyproject.toml", "backend/uv.lock", "scripts/restore_backup.py",
            "README.md", "scripts/ocr_resume.swift",
            "docs/GITHUB_RELEASE_GUIDE.md", "docs/PRIVACY.md",
            "docs/RELEASE_NOTES.md", "docs/RELEASE_CHECKS.md",
            "docs/Windows_Deployment.md",
        ]
        for relative in files:
            copy_file(ROOT / relative, package / relative)
        copy_sources(ROOT / "backend" / "app", package / "backend" / "app", {".py", ".md", ".html", ".json"})
        copy_sources(ROOT / "backend" / "migrations", package / "backend" / "migrations", {".sql"})
        copy_sources(ROOT / "deploy" / "windows", package / "deploy" / "windows", {".ps1", ".xml", ".example", ".py"})
        copy_sources(ROOT / "frontend" / "dist", package / "frontend" / "dist", {".html", ".js", ".css", ".svg", ".woff", ".woff2", ".png", ".ico"})
        copy_file(ROOT / "docs" / "Windows_Deployment.md", package / "Windows_Deployment.md")
        bundle_tools(package, cache)
        bundle_frontend_notices(package)
        # CMD expects CRLF. Scripts deliberately use ASCII to work in any code page.
        for filename in ("start_service.bat", "stop_service.bat"):
            path = package / filename
            content = path.read_text(encoding="ascii")
            path.write_bytes(content.replace("\n", "\r\n").encode("ascii"))
        check_release(package)
        write_manifest(package)
        archive_path = output / (PACKAGE_NAME + ".zip")
        with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(package.rglob("*")):
                if path.is_file():
                    archive.write(path, path.relative_to(package.parent).as_posix())
        checksum = hashlib.sha256(archive_path.read_bytes()).hexdigest()
        checksum_path = archive_path.with_suffix(".zip.sha256")
        checksum_path.write_text(checksum + "  " + archive_path.name + "\n", encoding="ascii")
    print(str(archive_path))
    print("SHA256: " + checksum)
    return archive_path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "dist")
    parser.add_argument("--skip-frontend-build", action="store_true")
    arguments = parser.parse_args()
    build(arguments.output.resolve(), arguments.skip_frontend_build)
