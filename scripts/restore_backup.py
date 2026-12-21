"""Inspect or restore an account backup. Stop the server before --restore.

Restores the SQLite database AND referenced files. Does not touch identity.sqlite3
or other accounts. The default is read-only; --restore is an explicit CLI action.
"""

import argparse
import json
import shutil
import sqlite3
from pathlib import Path


def backup_files(backup):
    manifest = json.loads((backup / "manifest.json").read_text())
    files = []
    for name in manifest["files"]:
        source = (backup / name).resolve()
        if not source.is_relative_to(backup) or not source.is_file():
            raise ValueError("Backup references an absent or unsafe file: " + name)
        files.append((name, source))
    if not (backup / "app.sqlite3").is_file():
        raise ValueError("Missing backup database")
    return files


def restore(backup, account):
    files = backup_files(backup)
    for name, source in files:
        target = (account / name).resolve()
        if not target.is_relative_to(account):
            raise ValueError("Unsafe destination file")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    with sqlite3.connect(backup / "app.sqlite3") as source_db:
        with sqlite3.connect(account / "app.sqlite3") as target_db:
            source_db.backup(target_db)
    (account / "app.sqlite3").chmod(0o600)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backup", type=Path, required=True)
    parser.add_argument("--restore", action="store_true")
    arguments = parser.parse_args()
    backup = arguments.backup.resolve()
    if backup.parent.name != "backups":
        parser.error("Select a backup inside the account backups directory")
    account = backup.parent.parent
    files = backup_files(backup)
    print("Backup:", backup)
    print("Account directory:", account)
    print("Referenced files:", len(files))
    with sqlite3.connect(backup / "app.sqlite3") as db:
        print("Database version:", db.execute("PRAGMA user_version").fetchone()[0])
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Backup database integrity check failed")
    if arguments.restore:
        restore(backup, account)
        print(
            "Restored database and referenced files. Start matching application source next."
        )
    else:
        print("Read-only inspection. Stop the server, then add --restore to restore.")


if __name__ == "__main__":
    main()
