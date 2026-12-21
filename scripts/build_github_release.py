"""Create a GitHub source release from an explicit list of code and public docs."""

import argparse
import hashlib
import json
import shutil
import tempfile
import zipfile
from pathlib import Path

from release_safety import check_release

ROOT = Path(__file__).resolve().parents[1]
PUBLIC_DOCS = [
    "docs/GITHUB_RELEASE_GUIDE.md", "docs/PRIVACY.md",
    "docs/RELEASE_NOTES.md", "docs/RELEASE_CHECKS.md",
    "docs/Windows_Deployment.md",
]
FILES = [
    "README.md", ".gitignore", ".env.example",
    "backend/pyproject.toml", "backend/uv.lock",
    "frontend/package.json", "frontend/package-lock.json",
    "frontend/index.html", "frontend/tsconfig.json",
    "frontend/vite.config.ts", "frontend/openapi.json",
    "start_service.bat", "stop_service.bat",
    "scripts/start.sh", "scripts/ocr_resume.swift",
    "scripts/generate_openapi.py", "scripts/restore_backup.py",
    "scripts/build_windows_package.py", "scripts/build_github_release.py",
    "scripts/release_safety.py", "scripts/check_ui.py",
    "scripts/acceptance_server.py",
]
SOURCE_TREES = {
    "backend/app": {".py", ".md", ".html", ".json"},
    "backend/migrations": {".sql"},
    "backend/tests": {".py"},
    "frontend/src": {".ts", ".tsx", ".css"},
    "deploy/windows": {".ps1", ".xml", ".example", ".py"},
}


def source_files():
    paths = []
    for name in FILES + PUBLIC_DOCS:
        paths.append(ROOT / name)
    for name in ("LICENSE", "LICENSE.md", "LICENSE.txt", "NOTICE", "NOTICE.md"):
        if (ROOT / name).is_file():
            paths.append(ROOT / name)
    for directory, extensions in SOURCE_TREES.items():
        for path in sorted((ROOT / directory).rglob("*")):
            if "__pycache__" in path.parts:
                continue
            if path.is_file() and path.suffix in extensions:
                paths.append(path)
    return sorted(paths)


def build(output):
    version = json.loads((ROOT / "frontend/package.json").read_text())["version"]
    package_name = "Resumia-" + version + "-github-source"
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="afi-public-release-") as folder:
        package = Path(folder) / package_name
        package.mkdir()
        for source in source_files():
            if source.is_symlink():
                raise ValueError("Source symlink is not allowed: " + source.name)
            target = package / source.relative_to(ROOT)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            if source.suffix == ".sh":
                target.chmod(0o755)
        result = check_release(package)
        result["method"] = "explicit source allowlist + path/text checks"
        (package / "RELEASE_PRIVACY_CHECK.json").write_text(
            json.dumps(result, indent=2) + "\n", encoding="utf-8"
        )
        lines = []
        for path in sorted(package.rglob("*")):
            if path.is_file():
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
                lines.append(digest + "  " + path.relative_to(package).as_posix())
        (package / "SHA256SUMS.txt").write_text("\n".join(lines) + "\n", encoding="ascii")
        check_release(package)
        archive_path = output / (package_name + ".zip")
        with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(package.rglob("*")):
                if not path.is_file():
                    continue
                name = path.relative_to(package.parent).as_posix()
                info = zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                mode = 0o644
                if path.suffix == ".sh":
                    mode = 0o755
                info.external_attr = (0o100000 | mode) << 16
                archive.writestr(info, path.read_bytes())
    digest = hashlib.sha256(archive_path.read_bytes()).hexdigest()
    archive_path.with_suffix(".zip.sha256").write_text(
        digest + "  " + archive_path.name + "\n", encoding="ascii"
    )
    print(archive_path)
    print("SHA256: " + digest)
    return archive_path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "release")
    arguments = parser.parse_args()
    build(arguments.output.resolve())
