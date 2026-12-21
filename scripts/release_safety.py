"""Check release paths and text without printing potentially sensitive values."""

import argparse
import re
from pathlib import Path

BLOCKED_PARTS = {
    ".git", ".venv", "venv", "node_modules", "__pycache__",
    ".pytest_cache", ".ruff_cache", ".build", "data", "accounts",
    "backups", "logs", "runtime", "screenshots",
}
BLOCKED_SUFFIXES = {
    ".sqlite", ".sqlite3", ".db", ".pdf", ".docx", ".doc",
    ".log", ".bak", ".pem", ".key", ".p12", ".pfx", ".pyc",
    ".sqlite-wal", ".sqlite-shm", ".sqlite3-wal", ".sqlite3-shm",
    ".db-wal", ".db-shm",
}
TEXT_SUFFIXES = {
    ".py", ".ts", ".tsx", ".js", ".css", ".html", ".json", ".sql",
    ".md", ".toml", ".lock", ".txt", ".swift", ".sh", ".ps1",
    ".bat", ".xml", ".example", ".gitignore",
}
PATTERNS = {
    "provider_key": r"\bsk-[A-Za-z0-9_-]{20,}",
    "github_token": r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})",
    "aws_key": r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b",
    "private_key": r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----",
    "local_home_path": r"/(?:Users|home)/[A-Za-z0-9_.-]+|[A-Za-z]:\\Users\\[A-Za-z0-9_.-]+",
}
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,})")
EXAMPLE_DOMAINS = {"example.com", "example.org", "example.net", "example.invalid", "fixture.invalid"}


def check_release(package):
    """Return file counts; reject unexpected paths, secrets and personal emails."""
    package = Path(package)
    errors = []
    file_count = 0
    text_count = 0
    for path in sorted(package.rglob("*")):
        relative = path.relative_to(package)
        name = relative.as_posix()
        if path.is_symlink():
            errors.append(name + ": symlink")
            continue
        if not path.is_file():
            continue
        file_count += 1
        if BLOCKED_PARTS.intersection(relative.parts):
            errors.append(name + ": private/generated directory")
        if path.suffix.lower() in BLOCKED_SUFFIXES:
            errors.append(name + ": private/generated file type")
        if path.name == ".DS_Store" or path.name.startswith("._"):
            errors.append(name + ": filesystem metadata")
        if path.name.startswith(".env") and path.name != ".env.example":
            errors.append(name + ": environment file")
        if path.suffix not in TEXT_SUFFIXES and path.name not in {".gitignore", "LICENSE", "NOTICE"}:
            continue
        text = path.read_text(encoding="utf-8")
        text_count += 1
        for kind, pattern in PATTERNS.items():
            if re.search(pattern, text):
                errors.append(name + ": " + kind)
        # Public third-party license attribution is preserved in full.
        if "licenses" in relative.parts or path.name == "LICENSE":
            continue
        for match in EMAIL.finditer(text):
            domain = match.group(1).lower()
            example = False
            for allowed in EXAMPLE_DOMAINS:
                if domain == allowed or domain.endswith("." + allowed):
                    example = True
            if domain == "users.noreply.github.com":
                example = True
            if not example:
                errors.append(name + ": non-example email")
                break
        if path.name == ".env.example":
            for line in text.splitlines():
                if "=" not in line or line.lstrip().startswith("#"):
                    continue
                key, value = line.split("=", 1)
                if key.strip() in {"OPENAI_API_KEY", "LLM_MODEL"} and value.strip():
                    errors.append(name + ": non-empty credential/model default")
    if errors:
        raise ValueError("Release safety check failed:\n" + "\n".join(errors))
    return {"files_checked": file_count, "text_files_checked": text_count}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    arguments = parser.parse_args()
    if not arguments.directory.is_dir():
        parser.error("directory must exist")
    print(check_release(arguments.directory))
