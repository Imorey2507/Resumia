CREATE TABLE IF NOT EXISTS work_runs (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('active','archived')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS publications (
    id TEXT PRIMARY KEY,
    work_id TEXT NOT NULL REFERENCES work_runs(id),
    resume_id TEXT NOT NULL REFERENCES resume_versions(id),
    snapshot_json TEXT NOT NULL CHECK(json_valid(snapshot_json)),
    key TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL
);
