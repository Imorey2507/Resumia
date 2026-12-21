CREATE TABLE v2_profiles (
    id TEXT PRIMARY KEY,
    revision_no INTEGER NOT NULL UNIQUE,
    payload_json TEXT NOT NULL CHECK(json_valid(payload_json)),
    created_at TEXT NOT NULL
);
CREATE TABLE v2_preferences (
    id INTEGER PRIMARY KEY CHECK(id=1),
    version INTEGER NOT NULL,
    payload_json TEXT NOT NULL CHECK(json_valid(payload_json)),
    updated_at TEXT NOT NULL
);
CREATE TABLE v2_searches (
    id TEXT PRIMARY KEY,
    work_id TEXT NOT NULL UNIQUE REFERENCES work_runs(id),
    profile_revision_id TEXT NOT NULL REFERENCES v2_profiles(id),
    preferences_json TEXT NOT NULL CHECK(json_valid(preferences_json)),
    target_count INTEGER NOT NULL CHECK(target_count>0),
    status TEXT NOT NULL CHECK(status IN ('searching','target_reached','exhausted','paused','cancelled')),
    scopes_json TEXT NOT NULL DEFAULT '[]',
    next_scope TEXT NOT NULL DEFAULT '',
    no_progress INTEGER NOT NULL DEFAULT 0,
    batch_no INTEGER NOT NULL DEFAULT 0,
    version INTEGER NOT NULL DEFAULT 1,
    confirmed INTEGER NOT NULL DEFAULT 0,
    task_id TEXT REFERENCES task_runs(id),
    created_at TEXT NOT NULL
);
CREATE TABLE v2_results (
    id TEXT PRIMARY KEY,
    work_id TEXT NOT NULL REFERENCES work_runs(id),
    position INTEGER NOT NULL,
    identity_key TEXT NOT NULL,
    aliases_json TEXT NOT NULL,
    card_json TEXT NOT NULL CHECK(json_valid(card_json)),
    references_json TEXT NOT NULL CHECK(json_valid(references_json)),
    selected INTEGER NOT NULL DEFAULT 0,
    UNIQUE(work_id,identity_key),
    UNIQUE(work_id,position)
);
CREATE TABLE v2_resume_items (
    id TEXT PRIMARY KEY,
    work_id TEXT NOT NULL REFERENCES work_runs(id),
    result_id TEXT NOT NULL REFERENCES v2_results(id),
    position INTEGER NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('queued','asking','awaiting_answers','writing','rendering','ready','paused','cancelled')),
    phase TEXT NOT NULL DEFAULT 'asking',
    questions_json TEXT NOT NULL DEFAULT '[]',
    draft_json TEXT NOT NULL DEFAULT '{}',
    answers_json TEXT NOT NULL DEFAULT '{}',
    document_json TEXT,
    content_hash TEXT,
    checks_json TEXT,
    artifact_id TEXT REFERENCES artifacts(id),
    ready_at TEXT,
    version INTEGER NOT NULL DEFAULT 1,
    task_id TEXT REFERENCES task_runs(id),
    UNIQUE(work_id,result_id),
    UNIQUE(work_id,position)
);
CREATE UNIQUE INDEX idx_v2_one_active ON v2_resume_items(work_id) WHERE status IN ('asking','awaiting_answers','writing','rendering','paused');
CREATE TABLE v2_operations (
    operation_key TEXT PRIMARY KEY,
    payload_hash TEXT NOT NULL,
    task_id TEXT REFERENCES task_runs(id),
    phase TEXT NOT NULL,
    status TEXT NOT NULL,
    response_json TEXT NOT NULL CHECK(json_valid(response_json))
);
CREATE TABLE v2_batches (
    search_id TEXT NOT NULL REFERENCES v2_searches(id),
    batch_no INTEGER NOT NULL,
    added_count INTEGER NOT NULL,
    scope TEXT NOT NULL,
    exhausted INTEGER NOT NULL,
    PRIMARY KEY(search_id,batch_no)
);
CREATE TABLE v2_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
