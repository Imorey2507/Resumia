PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;
PRAGMA busy_timeout = 5000;

CREATE TABLE profile_revisions (
    id TEXT PRIMARY KEY,
    revision_no INTEGER NOT NULL UNIQUE CHECK (revision_no > 0),
    basic_json TEXT NOT NULL CHECK (json_valid(basic_json)),
    knowledge_path TEXT NOT NULL,
    style_path TEXT NOT NULL,
    content_sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE preferences (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    version INTEGER NOT NULL CHECK (version > 0),
    payload_json TEXT NOT NULL CHECK (json_valid(payload_json)),
    updated_at TEXT NOT NULL
);

CREATE TABLE task_runs (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN (
        'profile_import', 'search', 'job_import', 'reevaluate',
        'resume_generate', 'resume_revise', 'resume_review', 'resume_export',
        'application_prepare', 'application_regenerate',
        'application_create', 'application_edit', 'resume_edit'
    )),
    status TEXT NOT NULL CHECK (status IN (
        'queued', 'running', 'cancelling', 'cancelled', 'interrupted',
        'succeeded', 'partial', 'failed'
    )),
    step TEXT NOT NULL,
    idempotency_key TEXT UNIQUE,
    input_hash TEXT NOT NULL,
    input_json TEXT NOT NULL CHECK (json_valid(input_json)),
    checkpoint_json TEXT NOT NULL CHECK (json_valid(checkpoint_json)),
    result_json TEXT NOT NULL CHECK (json_valid(result_json)),
    error_json TEXT CHECK (error_json IS NULL OR json_valid(error_json)),
    attempt_no INTEGER NOT NULL DEFAULT 1 CHECK (attempt_no > 0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE jobs (
    id TEXT PRIMARY KEY,
    identity_key TEXT NOT NULL UNIQUE,
    aliases_json TEXT NOT NULL CHECK (json_valid(aliases_json)),
    company TEXT NOT NULL,
    title TEXT NOT NULL,
    location_text TEXT,
    source_url TEXT,
    application_url TEXT,
    latest_snapshot_id TEXT REFERENCES job_snapshots(id),
    latest_evaluation_id TEXT REFERENCES job_evaluations(id),
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL
);

CREATE TABLE job_snapshots (
    id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES jobs(id),
    source_hash TEXT NOT NULL,
    payload_json TEXT NOT NULL CHECK (json_valid(payload_json)),
    fetched_at TEXT NOT NULL,
    UNIQUE (job_id, source_hash)
);

CREATE TABLE job_evaluations (
    id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES jobs(id),
    job_snapshot_id TEXT NOT NULL REFERENCES job_snapshots(id),
    profile_revision_id TEXT NOT NULL REFERENCES profile_revisions(id),
    criteria_json TEXT NOT NULL CHECK (json_valid(criteria_json)),
    evaluation_key TEXT NOT NULL UNIQUE,
    eligibility TEXT NOT NULL CHECK (eligibility IN ('qualified', 'pending', 'excluded')),
    priority TEXT CHECK (priority IN ('P1', 'P2', 'P3')),
    payload_json TEXT NOT NULL CHECK (json_valid(payload_json)),
    evaluated_at TEXT NOT NULL,
    CHECK (
        (eligibility = 'qualified' AND priority IS NOT NULL)
        OR (eligibility <> 'qualified' AND priority IS NULL)
    )
);

CREATE TABLE candidates (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES task_runs(id),
    candidate_key TEXT NOT NULL,
    source_url TEXT,
    company TEXT,
    title TEXT,
    outcome TEXT NOT NULL CHECK (outcome IN (
        'discovered', 'pending', 'qualified', 'excluded', 'error', 'duplicate'
    )),
    summary_json TEXT NOT NULL CHECK (json_valid(summary_json)),
    job_id TEXT REFERENCES jobs(id),
    evaluation_id TEXT REFERENCES job_evaluations(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (task_id, candidate_key)
);

CREATE TABLE artifacts (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('import_source', 'resume_pdf')),
    relative_path TEXT NOT NULL UNIQUE,
    file_name TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    size_bytes INTEGER NOT NULL CHECK (size_bytes >= 0),
    sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE resume_versions (
    id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES jobs(id),
    job_snapshot_id TEXT NOT NULL REFERENCES job_snapshots(id),
    profile_revision_id TEXT NOT NULL REFERENCES profile_revisions(id),
    version_no INTEGER NOT NULL CHECK (version_no > 0),
    parent_id TEXT REFERENCES resume_versions(id),
    operation_key TEXT NOT NULL UNIQUE,
    origin TEXT NOT NULL CHECK (origin IN ('generated', 'user_edit', 'ai_revision')),
    content_json TEXT NOT NULL CHECK (json_valid(content_json)),
    review_json TEXT NOT NULL CHECK (json_valid(review_json)),
    review_status TEXT NOT NULL CHECK (review_status IN ('unchecked', 'passed', 'advisory', 'blocked')),
    pdf_artifact_id TEXT REFERENCES artifacts(id),
    created_at TEXT NOT NULL,
    UNIQUE (job_id, version_no)
);

CREATE TABLE application_drafts (
    id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES jobs(id),
    resume_version_id TEXT NOT NULL REFERENCES resume_versions(id),
    version INTEGER NOT NULL CHECK (version > 0),
    status TEXT NOT NULL CHECK (status IN ('preparing', 'needs_input', 'ready', 'paused')),
    payload_json TEXT NOT NULL CHECK (json_valid(payload_json)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE submission_events (
    id TEXT PRIMARY KEY,
    application_id TEXT NOT NULL REFERENCES application_drafts(id),
    action TEXT NOT NULL CHECK (action IN ('marked_submitted', 'corrected')),
    supersedes_event_id TEXT REFERENCES submission_events(id),
    idempotency_key TEXT NOT NULL UNIQUE,
    payload_json TEXT NOT NULL CHECK (json_valid(payload_json)),
    recorded_at TEXT NOT NULL
);

CREATE INDEX idx_tasks_queue ON task_runs(status, created_at);
CREATE INDEX idx_candidates_task_outcome ON candidates(task_id, outcome);
CREATE INDEX idx_snapshots_job ON job_snapshots(job_id, fetched_at);
CREATE INDEX idx_evaluations_job ON job_evaluations(job_id, evaluated_at);
CREATE INDEX idx_resumes_job ON resume_versions(job_id, version_no);
CREATE INDEX idx_applications_job ON application_drafts(job_id, updated_at);
CREATE INDEX idx_submission_application ON submission_events(application_id, recorded_at);
