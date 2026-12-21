import hashlib
import json
import os
import sqlite3
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[3]


def uid():
    return str(uuid4())


def now():
    return datetime.now(timezone.utc).isoformat()


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def digest(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


account_id = ContextVar("account_id", default=None)


def storage_root():
    path = Path(os.getenv("DATA_DIR", str(ROOT / "data"))).resolve()
    path.mkdir(parents=True, exist_ok=True)
    os.chmod(path, 0o700)
    return path


@contextmanager
def account_scope(user_id):
    token = account_id.set(user_id)
    try:
        yield
    finally:
        account_id.reset(token)


def data_dir():
    path = storage_root()
    user_id = account_id.get()
    if user_id:
        from uuid import UUID

        UUID(user_id)
        path = path / "accounts" / user_id
    path.mkdir(parents=True, exist_ok=True)
    os.chmod(path, 0o700)
    return path


@contextmanager
def connect():
    db = sqlite3.connect(data_dir() / "app.sqlite3", timeout=5)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA busy_timeout=5000")
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def backup_consistent():
    import shutil

    root = data_dir()
    path = root / "app.sqlite3"
    if not path.exists():
        return None
    target = root / "backups" / uid()
    target.mkdir(parents=True)
    with sqlite3.connect(path) as source:
        with sqlite3.connect(target / "app.sqlite3") as destination:
            source.backup(destination)
        source.row_factory = sqlite3.Row
        names = set()
        tables = set()
        for row in source.execute("SELECT name FROM sqlite_master WHERE type='table'"):
            tables.add(row["name"])
        if "profile_revisions" in tables:
            for row in source.execute(
                "SELECT knowledge_path,style_path FROM profile_revisions"
            ):
                names.add(row["knowledge_path"])
                names.add(row["style_path"])
        if "artifacts" in tables:
            for row in source.execute("SELECT relative_path FROM artifacts"):
                names.add(row["relative_path"])
    for name in names:
        source_path = root / name
        if source_path.exists():
            destination = target / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source_path, destination)
    (target / "manifest.json").write_text(
        encode({"created_at": now(), "files": sorted(names)})
    )
    return target


def init():
    path = data_dir() / "app.sqlite3"
    with connect() as db:
        db.execute("PRAGMA journal_mode=WAL")
        version = db.execute("PRAGMA user_version").fetchone()[0]
    migrations = sorted((ROOT / "backend/migrations").glob("[0-9]*.sql"))
    pending = []
    for file in migrations:
        number = int(file.name.split("_")[0])
        if number > version:
            pending.append((number, file))
    if pending and version:
        backup_consistent()
    for number, file in pending:
        statements = []
        for line in file.read_text().splitlines():
            if not line.strip().upper().startswith("PRAGMA "):
                statements.append(line)
        sql = "\n".join(statements)
        with connect() as db:
            db.executescript(
                "BEGIN IMMEDIATE;\n"
                + sql
                + "\nPRAGMA user_version="
                + str(number)
                + ";\nCOMMIT;"
            )
    with connect() as db:
        db.execute(
            "UPDATE task_runs SET status=CASE WHEN json_extract(checkpoint_json,'$.superseded_by') IS NOT NULL THEN 'cancelled' ELSE 'interrupted' END WHERE status IN ('running','cancelling')"
        )
        from app.services.profile_v2 import migrate_legacy
        from app.services.flow_v2 import recover_startup

        migrate_legacy(db)
        recover_startup(db)
        referenced = set()
        for row in db.execute(
            "SELECT knowledge_path,style_path FROM profile_revisions"
        ):
            referenced.add(str(Path(row["knowledge_path"]).parent))
            referenced.add(str(Path(row["style_path"]).parent))
    profile_folder = data_dir() / "profile"
    if profile_folder.exists():
        import shutil

        for directory in profile_folder.iterdir():
            relative = str(directory.relative_to(data_dir()))
            if directory.is_dir() and relative not in referenced:
                shutil.rmtree(directory)
    if path.exists():
        os.chmod(path, 0o600)


def one(sql, args=()):
    with connect() as db:
        row = db.execute(sql, args).fetchone()
        return dict(row) if row else None


def many(sql, args=()):
    with connect() as db:
        rows = db.execute(sql, args).fetchall()
        result = []
        for row in rows:
            result.append(dict(row))
        return result
